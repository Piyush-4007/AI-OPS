"""Prometheus queries. CPU and memory describe the monitored container, relative to its limits."""
import math
import time

import requests

import config

NET = f'device=~"{config.NETWORK_DEVICES}"'

CPU = "100 * sum(rate(workload_cpu_usage_seconds_total[1m])) / sum(workload_cpu_limit_cores)"
RAM = "100 * sum(workload_memory_working_set_bytes) / sum(workload_memory_limit_bytes)"
DISK = '100 * (1 - max(node_filesystem_avail_bytes{mountpoint="/"}) / max(node_filesystem_size_bytes{mountpoint="/"}))'
NET_IN = f"sum(rate(node_network_receive_bytes_total{{{NET}}}[1m]))"
NET_OUT = f"sum(rate(node_network_transmit_bytes_total{{{NET}}}[1m]))"
LOAD = "max(node_load1)"
UPTIME = 'time() - max(process_start_time_seconds{job="testapp"})'


class MetricsUnavailable(Exception):
    """Prometheus is unreachable or has no data yet. Never report this as zero usage."""


def _get(path, params):
    try:
        response = requests.get(f"{config.PROMETHEUS_URL}/api/v1/{path}", params=params, timeout=5)
        response.raise_for_status()
        return response.json()["data"]["result"]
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
