"""Train the anomaly model on real normal data, and evaluate the exact file that ships.

1. Fit on normal recordings only (train1, train2).
2. Choose settings and the threshold on the validation recording.
3. Save the model, load the saved file, and score it once on the untouched test recordings,
   next to the Prometheus alerts that were firing during the same samples.
"""
import csv
import itertools
import json
import sys

import joblib
from sklearn.ensemble import IsolationForest

FEATURES = ["cpu", "memory", "errors", "latency", "requests"]
data, model_path, report_path = sys.argv[1:]
STEP = 5


def load(name):
    with open(f"{data}/{name}.csv", newline="") as f:
        return list(csv.DictReader(f))


def matrix(rows):
    return [[float(r[f]) for f in FEATURES] for r in rows]


def predict(model, rows):
    return [bool(s > model["threshold"]) for s in -model["forest"].score_samples(matrix(rows))]


def evaluate(rows, predicted):
    """Samples in the two minutes after a fault count as neither class, because averages still contain it."""
    scored = [(r["label"] != "normal", p) for r, p in zip(rows, predicted) if r["label"] != "recovery"]
    tp, fp = sum(t and p for t, p in scored), sum(p and not t for t, p in scored)
    fn, tn = sum(t and not p for t, p in scored), sum(not t and not p for t, p in scored)
    faults = []
    for label, group in itertools.groupby(zip(rows, predicted), key=lambda x: x[0]["label"]):
        group = list(group)
        if label not in ("normal", "recovery"):
            first = next((i for i, (_, p) in enumerate(group) if p), None)
            faults.append({"fault": label, "level": float(group[-1][0]["level"]), "detected_after_s": None if first is None else first * STEP})
    precision, recall = tp / (tp + fp) if tp + fp else 0.0, tp / (tp + fn) if tp + fn else 0.0
    return {"precision": round(precision, 3), "recall": round(recall, 3),
            "f1": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
            "false_alarm_rate": round(fp / (fp + tn), 4), "normal_samples": fp + tn, "fault_samples": tp + fn,
            "faults_detected": sum(f["detected_after_s"] is not None for f in faults), "faults": faults}


train, validation = load("train1") + load("train2"), load("validation")
best = None
for trees, samples, quantile in itertools.product([100, 300], [64, 256, 1.0], [0.98, 0.99, 0.995, 1.0]):
    forest = IsolationForest(n_estimators=trees, max_samples=samples, random_state=0).fit(matrix(train))
    scores = sorted(-forest.score_samples(matrix(train)))
    model = {"forest": forest, "features": FEATURES, "threshold": float(scores[int(quantile * (len(scores) - 1))])}
    f1 = evaluate(validation, predict(model, validation))["f1"]
    if best is None or f1 > best[0]:
        best = f1, {"trees": trees, "max_samples": samples, "threshold_quantile": quantile}, model
joblib.dump(best[2], model_path, compress=3)

shipped = joblib.load(model_path)
test = load("test1") + load("test2")
report = {"chosen_on_validation": best[1], "training_samples": len(train),
          "validation": evaluate(validation, predict(shipped, validation)),
          "test": {"model": evaluate(test, predict(shipped, test)),
                   "threshold_alerts": evaluate(test, [float(r["alerts"]) > 0 for r in test])}}
with open(report_path, "w", newline="\n") as f:
    json.dump(report, f, indent=1)
print(json.dumps(report, indent=1))
