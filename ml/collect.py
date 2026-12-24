"""Record real metrics from the test app while injecting labelled faults.

Usage: collect.py <output.csv> <seed> <normal|faults>
"""
import csv
import json
import random
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

APP, PROMETHEUS = "http://testapp:5001", "http://prometheus:9090"
QUERIES = {
    "cpu": "workload:cpu:percent",
    "memory": "workload:memory:percent",
    "errors": "sum(testapp:errors:percent) or vector(0)",
    "latency": "sum(testapp:latency:seconds) or vector(0)",
    "requests": "testapp:requests:rate",
    "alerts": 'count(ALERTS{alertstate="firing"}) or vector(0)',
}
STEP, WARMUP, FAULT, RECOVERY = 5, 150, 80, 130

out, seed, mode = sys.argv[1], int(sys.argv[2]), sys.argv[3]
rng = random.Random(seed)
state = {"label": "normal", "level": 0}


def call(path, method="GET"):
    try:
        urllib.request.urlopen(urllib.request.Request(APP + path, method=method), timeout=20).read()
    except (urllib.error.URLError, OSError):
        pass


def query(promql):
    with urllib.request.urlopen(f"{PROMETHEUS}/api/v1/query?" + urllib.parse.urlencode({"query": promql}), timeout=5) as r:
        return float(json.load(r)["data"]["result"][0]["value"][1])


def sample(rows, stop):
    start = time.time()
    while not stop.is_set():
        try:
            rows.append([round(time.time() - start), state["label"], state["level"]] + [round(query(q), 4) for q in QUERIES.values()])
        except (IndexError, OSError) as exc:
            print("missed sample:", exc, flush=True)
        stop.wait(STEP)


def repeat(path, per_second, seconds):
    end = time.time() + seconds
    while time.time() < end:
        threading.Thread(target=call, args=(path,), daemon=True).start()
        time.sleep(1 / per_second)


def inject(kind):
    if kind == "cpu":
        level = rng.choice([50, 70, 100, 200])
        call(f"/stress?seconds={FAULT}&percent={level}", "POST")
        time.sleep(FAULT)
    elif kind == "memory":
        level = rng.choice([200, 400, 600, 800])
        for _ in range(level // 100):
            call("/memory", "POST")
        time.sleep(FAULT)
        call("/memory/free", "POST")
    elif kind == "errors":
        level = rng.choice([0.2, 0.5, 1, 3])
        repeat("/error", level, FAULT)
    else:
        level = rng.choice([0.2, 0.5, 1])
        repeat("/slow", level, FAULT)
    return level


time.sleep(WARMUP)
rows, stop = [], threading.Event()
sampler = threading.Thread(target=sample, args=(rows, stop))
sampler.start()
if mode == "normal":
    time.sleep(35 * 60)
else:
    time.sleep(7 * 60)
    kinds = ["cpu", "memory", "errors", "slow"] * 2
    rng.shuffle(kinds)
    for kind in kinds:
        state.update(label=kind)
        first = len(rows)
        level = inject(kind)
        for row in rows[first:]:
            row[2] = level
        # Averages still contain the fault for up to two minutes, so this is neither class.
        state.update(label="recovery")
        time.sleep(RECOVERY)
        state.update(label="normal")
        time.sleep(30)
stop.set()
sampler.join()
with open(out, "w", newline="") as f:
    writer = csv.writer(f, lineterminator="\n")
    writer.writerow(["seconds", "label", "level", *QUERIES])
    writer.writerows(rows)
print("wrote", len(rows), "samples", flush=True)
