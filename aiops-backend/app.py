import json
import logging
import threading
from datetime import datetime, timezone

import joblib
import numpy as np
import requests
from flask import Flask, jsonify, request

import assistant
import config
import metrics
from alert_mailer import send_alert_email

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s [%(name)s] %(message)s")
log = logging.getLogger("app")

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 16 * 1024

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


# metric: (name, unit advice, warning above, critical above)
THRESHOLDS = {
    "cpu_percent": ("CPU", "check for runaway processes", 60, 80),
    "ram_percent": ("RAM", "check for a memory leak", 75, 85),
    "disk_percent": ("Disk", "clean up space", 80, 90),
}


def evaluate_alerts(live):
    alerts = []
    for key, (name, advice, warning, critical) in THRESHOLDS.items():
        value = live[key]
        if value > warning:
            severity = "critical" if value > critical else "warning"
            alerts.append({"severity": severity, "metric": name, "value": value, "timestamp": now(),
                           "message": f"{name} {severity} at {value}%: {advice}"})
    return alerts


@app.get("/api/alerts")
def get_alerts():
    alerts = evaluate_alerts(metrics.live())
    for alert in alerts:
        if alert["severity"] == "critical":
            send_alert_email(alert["metric"], alert["value"], "critical", alert["message"])
    return jsonify(alerts or [{"severity": "info", "metric": "System", "value": 0, "timestamp": now(),
                               "message": "All systems normal, no issues detected"}])


def detect(live):
    features = [live["cpu_percent"], live["ram_percent"], live["disk_percent"], live["network_in_bytes"], live["load_avg"]]
    score = float(model.decision_function(np.array([features]))[0])
    is_anomaly = score < 0
    if not is_anomaly:
        recommendation = "System is operating normally."
    elif live["cpu_percent"] > 60:
        recommendation = "High CPU: check for runaway processes, then consider restarting or scaling the app."
    elif live["ram_percent"] > 75:
        recommendation = "High memory use: possible leak. Consider restarting the app."
    else:
        recommendation = "Unusual behaviour detected. Watch the metrics for the next few minutes."
    return {
        "timestamp": now(), "is_anomaly": is_anomaly, "prediction": -1 if is_anomaly else 1,
        "confidence": min(100, max(0, round((0.5 - score) * 100, 1))), "recommendation": recommendation,
        "metrics": dict(zip(("cpu", "ram", "disk", "network_in", "load"), features)),
    }


@app.get("/api/anomaly")
def anomaly():
    if model is None:
        return jsonify(error="Model not loaded"), 503
    return jsonify(detect(metrics.live()))


@app.post("/api/chat")
def chat():
    body = request.get_json(silent=True)
    message = body.get("message") if isinstance(body, dict) else None
    context = {"environment": config.ENVIRONMENT}
    try:
        live = metrics.live()
        context.update(live, alerts=[a["message"] for a in evaluate_alerts(live)])
        if model is not None:
            context["anomaly_detected"] = detect(live)["is_anomaly"]
    except metrics.MetricsUnavailable as exc:
        context["metrics_error"] = str(exc)
    return jsonify(reply=assistant.chat(message, json.dumps(context)))


@app.get("/api/action/app-status")
def action_app_status():
    return app_metrics()


def repeat(method, path, times, timeout=10):
    """Send background load; individual failures are expected while the app is stressed."""
    def job():
        for _ in range(times):
            try:
                testapp(method, path, timeout)
            except requests.RequestException as exc:
                log.info("Load request %s failed: %s", path, exc)
    threading.Thread(target=job, daemon=True).start()


ACTIONS = {
    "stress": [("POST", "/stress?seconds=300", 1)],
    "memory-spike": [("POST", "/memory", 8)],
    "free-memory": [("POST", "/memory/free", 1)],
    "trigger-errors": [("GET", "/error", 20)],
    "slow-response": [("GET", "/slow", 3)],
    "cpu-load": [("GET", "/work", 10)],
    "restart-app": [("POST", "/restart", 1)],
    "full-stress": [("POST", "/stress?seconds=180", 1), ("POST", "/memory", 6), ("GET", "/error", 10), ("GET", "/work", 5), ("POST", "/disk", 1)],
    "full-stress-stop": [("POST", "/stress/stop", 1), ("POST", "/memory/free", 1)],
}


@app.post("/api/action/<name>")
def run_action(name):
    if name not in ACTIONS:
        return jsonify(error="Unknown action"), 404
    log.info("Action requested: %s", name)
    for method, path, times in ACTIONS[name]:
        if times == 1:
            testapp(method, path).raise_for_status()
        else:
            repeat(method, path, times)
    return jsonify(status="ok", action=name)


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
