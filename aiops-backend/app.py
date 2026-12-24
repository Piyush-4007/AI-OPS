import json
import logging
import threading
import time
from datetime import datetime, timezone

import joblib
import requests
from flask import Flask, jsonify, request

import assistant
import cluster
import config
import incidents
import metrics
import store
from auth import login_required, setup, user

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("app")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024
setup(app)
store.init()
if config.WATCH_INCIDENTS:
    incidents.start()

try:
    model = joblib.load(config.MODEL_PATH)
except Exception:
    log.exception("Anomaly model could not be loaded from %s", config.MODEL_PATH)
    model = None


def now():
    return datetime.now(timezone.utc).isoformat()


def testapp(method, path, timeout=5):
    return requests.request(method, config.TESTAPP_URL + path, timeout=timeout)


@app.errorhandler(metrics.MetricsUnavailable)
def metrics_unavailable(exc):
    return jsonify(error=str(exc)), 503


@app.errorhandler(assistant.AssistantError)
def assistant_error(exc):
    return jsonify(error=str(exc)), exc.status


@app.errorhandler(requests.RequestException)
def testapp_unreachable(exc):
    log.warning("Test app request failed: %s", exc)
    return jsonify(error="The monitored app is unreachable", status="unreachable"), 502


@app.get("/api/health")
def health():
    return jsonify(status="ok")


@app.get("/api/metrics/live")
def live_metrics():
    return jsonify(timestamp=now(), environment=config.ENVIRONMENT, **metrics.live())


@app.get("/api/metrics/history")
def history_metrics():
    return jsonify(metrics.history())


@app.get("/api/metrics/extended")
def extended_metrics():
    return jsonify(metrics.extended())


@app.get("/api/processes")
def processes():
    return jsonify(testapp("GET", "/processes").json())


@app.get("/api/app-metrics")
def app_metrics():
    return jsonify(testapp("GET", "/stats").json())


@app.get("/api/alerts")
def get_alerts():
    return jsonify(metrics.alerts() or [{"severity": "info", "metric": "System", "timestamp": now(),
                                         "message": "All systems normal, no issues detected"}])


def detect(sample):
    """Score one sample. The threshold was chosen on validation data (see ml/train.py)."""
    score = float(-model["forest"].score_samples([[sample[name] for name in model["features"]]])[0])
    is_anomaly = score > model["threshold"]
    return {
        "timestamp": now(), "is_anomaly": is_anomaly, "score": round(score, 3), "threshold": round(model["threshold"], 3),
        "recommendation": "Unusual compared with the recorded normal behaviour. Check Incidents and the metrics below."
                          if is_anomaly else "Behaviour matches the recorded normal behaviour.",
        "metrics": {name: round(sample[name], 2) for name in model["features"]},
    }


@app.get("/api/anomaly")
def anomaly():
    if model is None:
        return jsonify(error="Model not loaded"), 503
    return jsonify(detect(metrics.sample()))


@app.get("/api/incidents")
def list_incidents():
    return jsonify(store.incidents())


@app.get("/api/audit")
def audit_log():
    return jsonify(store.audit_log(request.args.get("incident", type=int)))


@app.post("/api/incidents/<int:incident>/<any(approve, reject):decision>")
@login_required
def decide(incident, decision):
    error = getattr(incidents, decision)(incident, user())
    return (jsonify(error=error), 409) if error else jsonify(store.get(incident))


@app.post("/api/chat")
@login_required
def chat():
    body = request.get_json(silent=True)
    message = body.get("message") if isinstance(body, dict) else None
    context = {"environment": config.ENVIRONMENT}
    try:
        context["alerts"] = [a["message"] for a in metrics.alerts()]
        live = metrics.live()
        context.update(live)
        if model is not None:
            context["anomaly_detected"] = detect(metrics.sample())["is_anomaly"]
    except metrics.MetricsUnavailable as exc:
        context["metrics_error"] = str(exc)
    return jsonify(reply=assistant.chat(message, json.dumps(context)))


@app.get("/api/action/app-status")
def action_app_status():
    return app_metrics()


def repeat(method, path, times, timeout=10):
    """Send background requests; individual failures are expected while the app is stressed."""
    def job():
        for _ in range(times):
            try:
                testapp(method, path, timeout)
            except requests.RequestException as exc:
                log.info("Load request %s failed: %s", path, exc)
    threading.Thread(target=job, daemon=True).start()


_surge = threading.Event()
_surge_ends = 0


def surge(seconds=480, per_second=config.SURGE_PER_SECOND):
    """Genuine traffic above what one replica can serve."""
    global _surge_ends
    if _surge.is_set() and time.monotonic() < _surge_ends:
        return  # Already running, so do not double the load.
    _surge.set()
    end = _surge_ends = time.monotonic() + seconds

    def client(delay):
        time.sleep(delay)  # Spread out, or all clients would send at the same instant and queue.
        while _surge.is_set() and time.monotonic() < end:
            started = time.monotonic()
            try:
                testapp("GET", "/work", 10)
            except requests.RequestException:
                pass
            time.sleep(max(0, 20 / per_second - (time.monotonic() - started)))
    for i in range(20):
        threading.Thread(target=client, args=(i / per_second,), daemon=True).start()


ACTIONS = {
    "stress": [("POST", "/stress?seconds=300", 1)],
    "memory-spike": [("POST", "/memory", 8)],
    "free-memory": [("POST", "/memory/free", 1)],
    "trigger-errors": [("POST", "/fault/pool", 1)],
    "slow-response": [("GET", "/slow", 3)],
    "cpu-load": [("GET", "/work", 10)],
    "restart-app": [("POST", "/restart", 1)],
    "full-stress": [("POST", "/stress?seconds=180", 1), ("POST", "/memory", 6), ("POST", "/fault/pool", 1), ("GET", "/work", 5), ("POST", "/disk", 1)],
    "full-stress-stop": [("POST", "/stress/stop", 1), ("POST", "/memory/free", 1), ("POST", "/fault/clear", 1)],
    "traffic-surge": [],
}


@app.post("/api/action/reset-replicas")
@login_required
def reset_replicas():
    if not cluster.available():
        return jsonify(error="Only available in Kubernetes"), 409
    try:
        cluster.scale(1)
    except requests.RequestException:
        log.exception("Reset replicas failed")
        return jsonify(error="Kubernetes refused or did not answer"), 502
    store.audit(user(), "action", "reset-replicas")
    return jsonify(status="ok", action="reset-replicas")


@app.post("/api/action/<name>")
@login_required
def run_action(name):
    if name not in ACTIONS:
        return jsonify(error="Unknown action"), 404
    store.audit(user(), "action", name)
    if name == "traffic-surge":
        surge()
    elif name == "full-stress-stop":
        _surge.clear()
    for method, path, times in ACTIONS[name]:
        if times == 1:
            testapp(method, path).raise_for_status()
        else:
            repeat(method, path, times)
    return jsonify(status="ok", action=name)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
