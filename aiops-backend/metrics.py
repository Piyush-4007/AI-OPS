"""Prometheus queries. CPU and memory describe the monitored container, relative to its limits."""
import math
import time

import requests

import config

NET = f'device=~"{config.NETWORK_DEVICES}"'

# Recorded by deploy/chart/files/rules.yaml, so alerts and the dashboard use the same figures.
CPU = "workload:cpu:percent"
RAM = "workload:memory:percent"
DISK = "node:disk:percent"
NET_IN = f"sum(rate(node_network_receive_bytes_total{{{NET}}}[1m]))"
NET_OUT = f"sum(rate(node_network_transmit_bytes_total{{{NET}}}[1m]))"
LOAD = "max(node_load1)"
UPTIME = 'time() - max(process_start_time_seconds{job="testapp"})'


class MetricsUnavailable(Exception):
    """Prometheus is unreachable or has no data yet. Never report this as zero usage."""


def _get(path, params, key="result"):
    try:
        response = requests.get(f"{config.PROMETHEUS_URL}/api/v1/{path}", params=params, timeout=5)
        response.raise_for_status()
        return response.json()["data"][key]
    except (requests.RequestException, KeyError, ValueError) as exc:
        raise MetricsUnavailable("Prometheus is unreachable") from exc


def query(promql, default=None):
    result = _get("query", {"query": promql})
    value = float(result[0]["value"][1]) if result else math.nan
    if math.isfinite(value):
        return value
    if default is None:
        raise MetricsUnavailable("Metrics are not available yet")
    return default


def query_range(promql):
    end = int(time.time())
    result = _get("query_range", {"query": promql, "start": end - 3600, "end": end, "step": "60s"})
    points = ((t, float(v)) for t, v in result[0]["values"]) if result else ()
    return [{"time": t, "value": round(v, 2)} for t, v in points if math.isfinite(v)]


def alerts():
    """Firing alerts, most severe first. A critical alert hides its own warning."""
    found = {}
    for alert in _get("alerts", {}, "alerts"):
        labels = alert["labels"]
        if alert["state"] == "firing" and (labels["alertname"] not in found or labels["severity"] == "critical"):
            found[labels["alertname"]] = {"name": labels["alertname"], "severity": labels["severity"], "metric": labels["metric"],
                                          "message": alert["annotations"]["summary"], "timestamp": alert["activeAt"]}
    return sorted(found.values(), key=lambda a: (a["severity"] != "critical", a["name"]))


def live():
    return {
        "cpu_percent": round(query(CPU), 2),
        "ram_percent": round(query(RAM), 2),
        "disk_percent": round(query(DISK, 0), 2),
        "network_in_bytes": round(query(NET_IN, 0), 2),
        "network_out_bytes": round(query(NET_OUT, 0), 2),
        "uptime_seconds": round(query(UPTIME, 0)),
        "load_avg": round(query(LOAD, 0), 2),
    }


def sample():
    """The anomaly model's inputs, defined exactly as in ml/collect.py."""
    return {"cpu": query(CPU), "memory": query(RAM), "errors": query("testapp:errors:percent", 0),
            "latency": query("testapp:latency:seconds", 0), "requests": query("testapp:requests:rate", 0)}


def recent():
    """Ten minutes in 30s steps, oldest first, for a diagnosis. None marks missing data."""
    end = int(time.time())

    def steps(values):
        points = {t: float(v) for t, v in values}
        return [round(points[t], 2) if math.isfinite(points.get(t, math.nan)) else None for t in range(end - 600, end + 1, 30)]

    series = {}
    for name, promql in {"cpu_percent": CPU, "memory_percent": RAM, "failed_requests_percent": "testapp:errors:percent",
                         "average_response_seconds": "testapp:latency:seconds", "requests_finished_per_second": "sum(rate(testapp_requests_total[1m]))",
                         "pods_answering": 'count(up{job="testapp"} == 1)'}.items():
        result = _get("query_range", {"query": promql, "start": end - 600, "end": end, "step": "30s"})
        series[name] = steps(result[0]["values"] if result else [])
    # Endpoints differ a lot in cost, so the total alone cannot explain CPU use. These count arrivals,
    # because an overloaded app finishes fewer requests, which looks like falling traffic. Fault injection
    # endpoints are left out, because they would give the answer away.
    by_path = _get("query_range", {"query": 'sum by (path) (rate(testapp_requests_started_total{path!~"/(stress|memory|fault|disk|restart).*"}[1m]))', "start": end - 600, "end": end, "step": "30s"})
    series["requests_arriving_per_second_by_path"] = {r["metric"]["path"]: steps(r["values"]) for r in by_path}
    return series


def history():
    return {"cpu": query_range(CPU), "ram": query_range(RAM), "network_in": query_range(NET_IN), "disk": query_range(DISK)}


def extended():
    def rate(name, labels=""):
        return round(query(f"sum(rate({name}{{{labels}}}[1m]))", 0), 4)

    return {
        "disk_io": {
            "read_bytes_sec": rate("node_disk_read_bytes_total"),
            "write_bytes_sec": rate("node_disk_written_bytes_total"),
            "read_ops_sec": rate("node_disk_reads_completed_total"),
            "write_ops_sec": rate("node_disk_writes_completed_total"),
        },
        "network_errors": {
            "errors_in": rate("node_network_receive_errs_total", NET),
            "errors_out": rate("node_network_transmit_errs_total", NET),
            "drops_in": rate("node_network_receive_drop_total", NET),
            "drops_out": rate("node_network_transmit_drop_total", NET),
        },
        "tcp": {
            "established": int(query("sum(node_netstat_Tcp_CurrEstab)", 0)),
            "time_wait": int(query("sum(node_sockstat_TCP_tw)", 0)),
            "total_sockets": int(query("sum(node_sockstat_sockets_used)", 0)),
        },
        "history": {
            "disk_read": query_range("sum(rate(node_disk_read_bytes_total[1m]))"),
            "disk_write": query_range("sum(rate(node_disk_written_bytes_total[1m]))"),
        },
    }
