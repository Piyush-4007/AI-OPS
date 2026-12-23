import json
import os
import sys
import tempfile
from types import SimpleNamespace

import pytest
import requests

os.environ.update(DATABASE=os.path.join(tempfile.mkdtemp(), "test.db"), ADMIN_PASSWORD="test-password", SESSION_SECRET="test-secret")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as backend
import assistant
import auth
import cluster
import config
import diagnosis
import incidents
import metrics
import store

NORMAL = {"cpu_percent": 5.0, "ram_percent": 20.0, "disk_percent": 30.0, "network_in_bytes": 900.0,
          "network_out_bytes": 900.0, "uptime_seconds": 60, "load_avg": 0.1}


@pytest.fixture
def anonymous(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATABASE", str(tmp_path / "aiops.db"))
    store.init()
    auth._failures.clear()
    return backend.app.test_client()


@pytest.fixture
def client(anonymous):
    assert anonymous.post("/api/login", json={"password": "test-password"}).status_code == 200
    return anonymous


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
    monkeypatch.setattr(assistant, "client", SimpleNamespace(messages=SimpleNamespace(create=create)))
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
    monkeypatch.setattr(assistant, "client", None)
    assert client.post("/api/chat", json={"message": "hi"}).status_code == 503


# --- login

@pytest.mark.parametrize("path", ["/api/chat", "/api/action/restart-app", "/api/action/reset-replicas",
                                  "/api/incidents/1/approve", "/api/incidents/1/reject"])
def test_changes_need_login(anonymous, path):
    assert anonymous.post(path, json={}).status_code == 401


def test_every_post_route_is_protected():
    public = {"auth.login", "auth.logout"}
    posts = {r.endpoint for r in backend.app.url_map.iter_rules() if "POST" in r.methods} - public
    assert posts and all(hasattr(backend.app.view_functions[e], "__wrapped__") for e in posts)


def test_wrong_passwords_are_limited(anonymous):
    codes = [anonymous.post("/api/login", json={"password": "wrong"}).status_code for _ in range(6)]
    assert codes == [401] * 5 + [429]
    assert anonymous.post("/api/login", json={"password": "test-password"}).status_code == 429


def test_login_is_impossible_without_a_configured_password(anonymous, monkeypatch):
    monkeypatch.setattr(config, "ADMIN_PASSWORD", "")
    assert anonymous.post("/api/login", json={"password": ""}).status_code == 503
    assert anonymous.post("/api/action/restart-app").status_code == 401


def test_other_origins_are_refused(client):
    assert client.post("/api/action/rm-rf", headers={"Origin": "http://localhost:3000"}).status_code == 403
    assert client.post("/api/action/rm-rf", headers={"Origin": "http://localhost"}).status_code == 404


# --- incidents

CPU_ALERT = {"name": "HighCPU", "severity": "critical", "metric": "CPU", "message": "CPU is high", "timestamp": "2026-01-01T00:00:00Z"}


@pytest.fixture
def incident(client, monkeypatch):
    """An incident waiting for approval, with a controllable clock, alerts and cluster."""
    world = SimpleNamespace(alerts=[CPU_ALERT], calls=[], time=0.0, fix="restart_testapp", diagnoses=0)

    def diagnose(_):
        world.diagnoses += 1
        return {"cause": "x", "evidence": [], "confidence": "high", "fix": world.fix, "fix_reason": "y", "source": "test"}
    monkeypatch.setattr(metrics, "alerts", lambda: world.alerts)
    monkeypatch.setattr(diagnosis, "diagnose", diagnose)
    monkeypatch.setattr(incidents, "SETTLE", 0)
    monkeypatch.setattr(incidents, "_quiet_since", None)
    monkeypatch.setattr(incidents.time, "monotonic", lambda: world.time)
    monkeypatch.setattr(cluster, "available", lambda: True)
    monkeypatch.setattr(cluster, "replicas", lambda: 1)
    monkeypatch.setattr(cluster, "restart", lambda: world.calls.append("restart"))
    monkeypatch.setattr(cluster, "scale", lambda n: world.calls.append(n))
    incidents.tick()
    incidents.tick()
    return world


def quiet(world):
    world.alerts = []
    incidents.tick()
    world.time += incidents.QUIET_AFTER_FIX
    incidents.tick()


def test_nothing_runs_without_approval(client, incident):
    for _ in range(3):
        incidents.tick()
    assert store.get(1)["status"] == "awaiting" and incident.calls == [] and incident.diagnoses == 1


def test_approved_fix_runs_once_and_recovery_is_recorded(client, incident):
    assert client.post("/api/incidents/1/approve").status_code == 200
    assert client.post("/api/incidents/1/approve").status_code == 409
    assert incident.calls == ["restart"]
    quiet(incident)
    assert store.get(1)["status"] == "recovered"
    events = [e["event"] for e in reversed(client.get("/api/audit?incident=1").json)]
    assert events == ["opened", "diagnosed", "approved", "fix started", "recovered"]


def test_rejected_fix_never_runs(client, incident):
    assert client.post("/api/incidents/1/reject").status_code == 200
    assert client.post("/api/incidents/1/approve").status_code == 409
    quiet(incident)
    assert store.get(1)["status"] == "resolved" and incident.calls == []


def test_fix_that_does_not_help_is_reported(client, incident, monkeypatch):
    client.post("/api/incidents/1/approve")
    monkeypatch.setattr(incidents, "FIX_TIMEOUT", -1)
    incidents.tick()
    assert store.get(1)["status"] == "failed"


def test_failed_fix_leads_to_a_new_diagnosis_that_knows_about_it(client, incident, monkeypatch):
    client.post("/api/incidents/1/approve")
    monkeypatch.setattr(incidents, "FIX_TIMEOUT", -1)
    for _ in range(3):
        incidents.tick()
    assert store.get(2)["status"] == "awaiting" and incident.diagnoses == 2 and incident.calls == ["restart"]
    assert [(f["fix"], f["result"]) for f in store.recent_fixes()] == [("restart_testapp", "failed")]


def test_a_dip_after_a_fix_is_not_called_recovery(client, incident):
    client.post("/api/incidents/1/approve")
    incident.alerts = []
    incidents.tick()
    incident.time += incidents.QUIET + 10
    incidents.tick()
    assert store.get(1)["status"] == "fixing"


def test_a_short_gap_in_alerts_is_the_same_incident(client, incident):
    incident.alerts = []
    incidents.tick()
    incident.alerts = [CPU_ALERT]
    incident.time += incidents.QUIET
    incidents.tick()
    assert len(store.incidents()) == 1 and store.get(1)["closed"] is None


# --- diagnosis

@pytest.fixture
def ask(claude, client, monkeypatch):
    evidence = {"alerts": [CPU_ALERT], "metrics_last_10_minutes_every_30s": {"requests_finished_per_second": [3.0]}}
    monkeypatch.setattr(diagnosis, "client", assistant.client)
    monkeypatch.setattr(diagnosis, "collect", lambda incident: evidence)
    return evidence


def reply_with(monkeypatch, text, stop="end_turn"):
    response = SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason=stop, usage=SimpleNamespace(input_tokens=1, output_tokens=1))
    monkeypatch.setattr(diagnosis, "client", SimpleNamespace(messages=SimpleNamespace(create=lambda **k: response)))


@pytest.mark.parametrize("text,stop", [("ok", "end_turn"), ('{"fix": "delete_everything"}', "end_turn"), ("{}", "max_tokens"), ("", "refusal")])
def test_unusable_answers_fall_back_to_a_saved_example(ask, monkeypatch, text, stop):
    reply_with(monkeypatch, text, stop)
    answer = diagnosis.diagnose({"id": 1})
    assert answer["source"] == "saved example" and answer["fix"] in diagnosis.FIXES


def test_daily_diagnosis_limit(ask, claude, monkeypatch):
    monkeypatch.setattr(config, "DIAGNOSIS_DAILY_LIMIT", 2)
    for _ in range(4):
        diagnosis.diagnose({"id": 1})
    assert len(claude) == 2


def test_replay_mode_never_calls_claude(ask, claude, monkeypatch):
    monkeypatch.setattr(config, "DIAGNOSIS_MODE", "replay")
    assert diagnosis.diagnose({"id": 1})["fix"] == "restart_testapp"
    ask["metrics_last_10_minutes_every_30s"]["requests_finished_per_second"] = [3.0, 15.0]
    assert diagnosis.diagnose({"id": 1})["fix"] == "scale_testapp"
    assert not claude


def test_saved_examples_are_valid():
    with open(os.path.join(os.path.dirname(diagnosis.__file__), "replay.json"), encoding="utf-8") as f:
        for answer in json.load(f).values():
            assert set(answer) == set(diagnosis.SCHEMA["required"]) and answer["fix"] in diagnosis.FIXES


@pytest.mark.parametrize("text,leak", [
    ("key sk-ant-REDACTED", "abcdef"), ("Authorization: Bearer abc.def.ghijkl", "ghijkl"),
    ("DB_PASSWORD=hunter2 ok", "hunter2"), ('{"api_key": "zzz999"}', "zzz999"), ("postgres://app:s3cret@db/x", "s3cret"),
    ("mail someone@example.com", "someone"), ("AKIAIOSFODNN7EXAMPLE", "IOSFODNN"),
])
def test_secrets_are_removed(text, leak):
    assert leak not in json.dumps(diagnosis.redact({"logs": [text]}))
    assert diagnosis.redact("GET / failed: 20 of 20 connections") == "GET / failed: 20 of 20 connections"
