"""Workload that AIOps monitors. It can be stressed on purpose and reports its own usage."""
import math
import os
import random
import signal
import subprocess
import sys
import threading
import time

import psutil
from flask import Flask, Response, jsonify, request
from prometheus_client import CONTENT_TYPE_LATEST, REGISTRY, Counter, Histogram, generate_latest
from prometheus_client.core import CounterMetricFamily, GaugeMetricFamily

app = Flask(__name__)

CGROUP = os.environ.get("CGROUP_PATH", "/sys/fs/cgroup")
MAX_MEMORY_MB = int(os.environ.get("MAX_MEMORY_MB", "800"))
MAX_STRESS_SECONDS = 600

REQUESTS = Counter("testapp_requests_total", "HTTP requests", ["path", "status"])
STARTED = Counter("testapp_requests_started_total", "HTTP requests received, finished or not", ["path"])
LATENCY = Histogram("testapp_request_seconds", "Request duration", ["path"],
                    buckets=(0.01, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10))

UNCOUNTED = ("/metrics", "/healthz", "/stats", "/processes")

_lock = threading.Lock()
_memory_hog = []
_pool_exhausted = threading.Event()
_stress = []
_stats = {"requests": 0, "errors": 0, "cpu_jobs": 0, "times": [], "start": time.time()}


def _read(name):
    with open(os.path.join(CGROUP, name)) as f:
        return f.read().strip()


def container_usage():
    """CPU seconds, CPU limit, memory in use and memory limit of this container (cgroup v2)."""
    cpu = dict(line.split() for line in _read("cpu.stat").splitlines())
    quota, period = _read("cpu.max").split()
    memory = dict(line.split() for line in _read("memory.stat").splitlines())
    limit = _read("memory.max")
    return {
        "cpu_seconds": int(cpu["usage_usec"]) / 1e6,
        "cpu_limit": os.cpu_count() if quota == "max" else int(quota) / int(period),
        # Same definition Kubernetes uses: reclaimable file cache does not count.
        "memory": max(0, int(_read("memory.current")) - int(memory.get("inactive_file", 0))),
        "memory_limit": psutil.virtual_memory().total if limit == "max" else int(limit),
    }


class ContainerCollector:
    def collect(self):
        try:
            usage = container_usage()
        except (OSError, KeyError, ValueError):
            return
        yield CounterMetricFamily("workload_cpu_usage_seconds", "CPU time used by the container", value=usage["cpu_seconds"])
        yield GaugeMetricFamily("workload_cpu_limit_cores", "CPU limit of the container", value=usage["cpu_limit"])
        yield GaugeMetricFamily("workload_memory_working_set_bytes", "Memory in use", value=usage["memory"])
        yield GaugeMetricFamily("workload_memory_limit_bytes", "Memory limit", value=usage["memory_limit"])


REGISTRY.register(ContainerCollector())


@app.before_request
def _start_timer():
    request.environ["started"] = time.time()
    if request.url_rule and request.url_rule.rule not in UNCOUNTED:
        STARTED.labels(request.url_rule.rule).inc()


@app.after_request
def _record(response):
    path = request.url_rule.rule if request.url_rule else "unknown"
    if path in UNCOUNTED:
        return response
    elapsed = time.time() - request.environ["started"]
    REQUESTS.labels(path, response.status_code).inc()
    LATENCY.labels(path).observe(elapsed)
    with _lock:
        _stats["requests"] += 1
        _stats["errors"] += response.status_code >= 500
        _stats["times"] = (_stats["times"] + [elapsed * 1000])[-100:]
    return response


@app.get("/healthz")
def healthz():
    return jsonify(status="ok")


@app.get("/metrics")
def metrics():
    return Response(generate_latest(), content_type=CONTENT_TYPE_LATEST)


@app.get("/")
def home():
    if _pool_exhausted.is_set() and random.random() < 0.6:
        app.logger.error("GET / failed: connection pool exhausted, 20 of 20 connections in use, none returned")
        return jsonify(error="Service unavailable"), 503
    return jsonify(status="running")


@app.post("/fault/pool")
def exhaust_pool():
    """Requests keep failing until the process is replaced, like leaked database connections."""
    _pool_exhausted.set()
    return jsonify(status="pool exhausted")


@app.post("/fault/clear")
def clear_pool():
    _pool_exhausted.clear()
    return jsonify(status="ok")


@app.get("/work")
def work():
    primes = sum(1 for n in range(2, 50000) if all(n % i for i in range(2, int(math.sqrt(n)) + 1)))
    with _lock:
        _stats["cpu_jobs"] += 1
    return jsonify(primes_found=primes)


@app.get("/slow")
def slow():
    time.sleep(3)
    return jsonify(status="slow response", delay_ms=3000)


@app.get("/error")
def error():
    app.logger.error("GET /error failed: invalid order id")
    return jsonify(error="Invalid order id"), 500


@app.post("/memory")
def allocate_memory():
    with _lock:
        if len(_memory_hog) + 100 <= MAX_MEMORY_MB:
            _memory_hog.extend("x" * 1024 * 1024 for _ in range(100))
        return jsonify(total_kept_mb=len(_memory_hog))


@app.post("/memory/free")
def free_memory():
    with _lock:
        _memory_hog.clear()
    return jsonify(status="memory freed")


def _stop_stress():
    with _lock:
        for proc in _stress:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
        _stress.clear()


@app.post("/stress")
def start_stress():
    seconds = min(MAX_STRESS_SECONDS, max(1, request.args.get("seconds", 300, type=int)))
    percent = min(200, max(1, request.args.get("percent", 200, type=int)))
    _stop_stress()
    # Two processes share the load, in slices of 0.1s. Low priority, so health checks and
    # metrics still answer while the CPU is saturated.
    code = ("import os,time\nos.nice(15)\nend=time.time()+%d\nbusy=%f\n"
            "while time.time()<end:\n s=time.time()\n while time.time()-s<busy: pass\n time.sleep(0.1-busy)") % (seconds, percent / 2000)
    with _lock:
        _stress.extend(subprocess.Popen([sys.executable, "-c", code]) for _ in range(2))
    return jsonify(status="stress started", seconds=seconds)


@app.post("/stress/stop")
def stop_stress():
    _stop_stress()
    return jsonify(status="stress stopped")


def _disk_job():
    path = "/tmp/stresstest"
    try:
        with open(path, "wb") as f:
            for _ in range(200):
                f.write(os.urandom(1024 * 1024))
            f.flush()
            os.fsync(f.fileno())
    except OSError as exc:
        app.logger.error("Disk stress failed: %s", exc)
    finally:
        if os.path.exists(path):
            os.remove(path)


@app.post("/disk")
def disk():
    threading.Thread(target=_disk_job, daemon=True).start()
    return jsonify(status="disk write started")


@app.post("/restart")
def restart():
    """Exit so that Docker or Kubernetes starts a fresh container."""
    app.logger.info("Shutting down")
    _stop_stress()
    threading.Timer(0.5, os.kill, (os.getppid(), signal.SIGTERM)).start()
    return jsonify(status="restarting")


@app.get("/processes")
def processes():
    procs = list(psutil.process_iter(["pid", "username", "memory_info", "cmdline", "name"]))
    for proc in procs:
        try:
            proc.cpu_percent()
        except psutil.Error:
            pass
    time.sleep(0.3)
    try:
        limit = container_usage()["memory_limit"]
    except (OSError, KeyError, ValueError):
        limit = psutil.virtual_memory().total
    rows = []
    for proc in procs:
        try:
            rows.append({"pid": proc.pid, "user": proc.info["username"], "cpu": round(proc.cpu_percent(), 1),
                         "mem": round(100 * proc.info["memory_info"].rss / limit, 1) if proc.info["memory_info"] else 0,
                         "name": " ".join(" ".join(proc.info["cmdline"] or [proc.info["name"]]).split())[:60]})
        except psutil.Error:
            continue
    return jsonify(sorted(rows, key=lambda r: r["cpu"], reverse=True)[:10])


@app.get("/stats")
def stats():
    with _lock:
        requests_, errors, times = _stats["requests"], _stats["errors"], list(_stats["times"])
        jobs, held = _stats["cpu_jobs"], len(_memory_hog)
    rate = round(errors / requests_ * 100, 2) if requests_ else 0
    return jsonify(total_requests=requests_, error_count=errors, error_rate_percent=rate, cpu_jobs_run=jobs,
                   memory_allocated_mb=held, avg_response_time_ms=round(sum(times) / len(times), 2) if times else 0,
                   uptime_seconds=round(time.time() - _stats["start"], 1), status="healthy" if rate < 5 else "degraded")
