import os
import sys
from types import SimpleNamespace

import pytest
import requests

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as backend
import assistant
import config
import metrics

NORMAL = {"cpu_percent": 5.0, "ram_percent": 20.0, "disk_percent": 30.0, "network_in_bytes": 900.0,
          "network_out_bytes": 900.0, "uptime_seconds": 60, "load_avg": 0.1}


@pytest.fixture
def client():
    return backend.app.test_client()


@pytest.fixture
def live(monkeypatch):
    values = dict(NORMAL)
    monkeypatch.setattr(metrics, "live", lambda: dict(values))
    monkeypatch.setattr(metrics, "alerts", lambda: [])
    return values


def test_prometheus_failure_is_not_reported_as_zero(client, monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(metrics.requests, "get", fail)
    for path in ("/api/metrics/live", "/api/metrics/history", "/api/alerts", "/api/anomaly"):
        assert client.get(path).status_code == 503


def firing(name, severity, state="firing"):
    return {"state": state, "activeAt": "2026-01-01T00:00:00Z", "annotations": {"summary": name},
            "labels": {"alertname": name, "severity": severity, "metric": "CPU"}}


def test_alerts_come_from_prometheus(client, monkeypatch):
    data = [firing("HighCPU", "warning"), firing("HighCPU", "critical"), firing("AppDown", "critical", "pending"), firing("Slow", "warning")]
    monkeypatch.setattr(metrics, "_get", lambda path, params, key: data)
    assert [(a["name"], a["severity"]) for a in client.get("/api/alerts").json] == [("HighCPU", "critical"), ("Slow", "warning")]
    data.clear()
    assert [a["severity"] for a in client.get("/api/alerts").json] == ["info"]


def test_actions_need_post_and_a_known_name(client):
    assert client.get("/api/action/restart-app").status_code == 405
    assert client.post("/api/action/rm-rf").status_code == 404


def test_unreachable_testapp_returns_502(client, monkeypatch):
    def fail(*args, **kwargs):
        raise requests.ConnectionError("down")
    monkeypatch.setattr(backend.requests, "request", fail)
    assert client.post("/api/action/restart-app").status_code == 502


@pytest.fixture
def claude(monkeypatch):
    calls = []

    def create(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(content=[SimpleNamespace(type="thinking"), SimpleNamespace(type="text", text="ok")],
                               stop_reason="end_turn", usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    monkeypatch.setattr(assistant, "_client", SimpleNamespace(messages=SimpleNamespace(create=create)))
    monkeypatch.setattr(assistant, "_usage", {"day": None, "count": 0})
    return calls


def test_chat_returns_only_text(client, live, claude):
    response = client.post("/api/chat", json={"message": "hi"})
    assert response.json == {"reply": "ok"}
    assert claude[0]["model"] == config.CLAUDE_MODEL


@pytest.mark.parametrize("body", [{}, [], {"message": " "}, {"message": 5}, {"message": "x" * 1001}])
def test_chat_rejects_bad_input_without_calling_claude(client, live, claude, body):
    assert client.post("/api/chat", json=body).status_code == 400
    assert not claude


def test_chat_daily_limit(client, live, claude, monkeypatch):
    monkeypatch.setattr(config, "CHAT_DAILY_LIMIT", 2)
    codes = [client.post("/api/chat", json={"message": "hi"}).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert len(claude) == 2


def test_chat_without_key(client, live, monkeypatch):
    monkeypatch.setattr(assistant, "_client", None)
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 503
