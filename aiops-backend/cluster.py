"""The few Kubernetes API calls AIOps needs. RBAC allows nothing else (see the Helm chart)."""
import os

import requests

import store

ACCOUNT = "/var/run/secrets/kubernetes.io/serviceaccount"
MAX_REPLICAS = 3
SELECTOR = {"labelSelector": "app.kubernetes.io/name=testapp"}


def available():
    return os.path.exists(f"{ACCOUNT}/token")


def _call(method, path, **kwargs):
    with open(f"{ACCOUNT}/token") as f:  # Rotated by Kubernetes, so read every time.
        token = f.read()
    with open(f"{ACCOUNT}/namespace") as f:
        namespace = f.read()
    headers = {"Authorization": f"Bearer {token}", **kwargs.pop("headers", {})}
    response = requests.request(method, f"https://kubernetes.default.svc{path.format(ns=f'namespaces/{namespace}')}",
                                headers=headers, verify=f"{ACCOUNT}/ca.crt", timeout=10, **kwargs)
    response.raise_for_status()
    return response


def replicas():
    return _call("GET", "/apis/apps/v1/{ns}/deployments/testapp").json()["spec"]["replicas"]


def _patch(spec):
    _call("PATCH", "/apis/apps/v1/{ns}/deployments/testapp", json={"spec": spec},
          headers={"Content-Type": "application/strategic-merge-patch+json"})


def restart():
    _patch({"template": {"metadata": {"annotations": {"kubectl.kubernetes.io/restartedAt": store.now()}}}})


def scale(count):
    _patch({"replicas": max(1, min(MAX_REPLICAS, count))})


def evidence():
    pods, logs = [], {}
    for pod in _call("GET", "/api/v1/{ns}/pods", params=SELECTOR).json()["items"]:
        name = pod["metadata"]["name"]
        status = (pod["status"].get("containerStatuses") or [{}])[0]
        last = status.get("lastState", {}).get("terminated") or {}
        pods.append({"name": name, "phase": pod["status"]["phase"], "ready": status.get("ready"), "started": pod["status"].get("startTime"),
                     "restarts": status.get("restartCount"), "last_exit": last.get("reason")})
        try:
            logs[name] = _call("GET", f"/api/v1/{{ns}}/pods/{name}/log", params={"tailLines": 40, "limitBytes": 6000}).text
        except requests.RequestException:
            logs[name] = "unavailable"
    events = sorted(_call("GET", "/api/v1/{ns}/events", params={"limit": 300}).json()["items"], key=lambda e: e.get("lastTimestamp") or "")
    return {"pods": pods, "logs": logs, "events": [
        {"time": e.get("lastTimestamp"), "reason": e["reason"], "message": e["message"][:200], "count": e.get("count")}
        for e in events if e["involvedObject"]["name"].startswith("testapp")][-10:]}
