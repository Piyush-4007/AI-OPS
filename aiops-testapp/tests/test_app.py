import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as testapp


@pytest.fixture
def client():
    return testapp.app.test_client()


def test_container_usage(tmp_path, monkeypatch, client):
    for name, text in {"cpu.stat": "usage_usec 2500000\nuser_usec 1", "cpu.max": "50000 100000",
                       "memory.current": "1000", "memory.max": "4000", "memory.stat": "anon 1\ninactive_file 200"}.items():
        (tmp_path / name).write_text(text)
    monkeypatch.setattr(testapp, "CGROUP", str(tmp_path))
    assert testapp.container_usage() == {"cpu_seconds": 2.5, "cpu_limit": 0.5, "memory": 800, "memory_limit": 4000}
    assert b"workload_cpu_usage_seconds_total 2.5" in client.get("/metrics").data


def test_errors_are_counted(client):
    before = client.get("/stats").json["error_count"]
    assert client.get("/error").status_code == 500
    assert client.get("/stats").json["error_count"] == before + 1


def test_memory_is_capped_and_freed(client, monkeypatch):
    monkeypatch.setattr(testapp, "MAX_MEMORY_MB", 100)
    assert client.post("/memory").json["total_kept_mb"] == 100
    assert client.post("/memory").json["total_kept_mb"] == 100
    client.post("/memory/free")
    assert client.get("/stats").json["memory_allocated_mb"] == 0


def test_state_changes_need_post(client):
    for path in ("/memory", "/stress", "/restart", "/disk"):
        assert client.get(path).status_code == 405
