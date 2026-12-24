"""Watches alerts, opens one incident at a time and follows it until recovery.

open -> awaiting (a fix needs approval) or monitoring (no fix suggested)
awaiting -> fixing (approved) or monitoring (rejected)
fixing -> recovered, or failed when alerts still fire after FIX_TIMEOUT. A failed incident is closed,
          so a new one gets a fresh diagnosis that knows which fix did not help.
Any other incident is closed as "resolved" once its alerts stop.
"""
import logging
import threading
import time
from datetime import datetime, timezone

import requests

import cluster
import diagnosis
import metrics
import store

log = logging.getLogger("incidents")

POLL = 5
SETTLE = 15         # Wait for related alerts before diagnosing.
QUIET = 30          # Alerts must stay silent this long before an incident is closed.
QUIET_AFTER_FIX = 90  # Longer than an alert needs to fire again, so a brief dip is not called recovery.
FIX_TIMEOUT = 360

_quiet_since = None


def _age(timestamp):
    return (datetime.now(timezone.utc) - datetime.fromisoformat(timestamp)).total_seconds()


def tick():
    global _quiet_since
    alerts = metrics.alerts()
    incident = store.open_incident()
    if incident is None:
        _quiet_since = None
        if alerts:
            store.create(alerts)
        return

    known = {a["name"]: a for a in incident["alerts"]}
    new = [a for a in alerts if a["name"] not in known]
    if alerts:
        _quiet_since = None
        store.update(incident["id"], alerts=list({**known, **{a["name"]: a for a in alerts}}.values()))
        for alert in new:
            store.audit("system", "alert added", alert["message"], incident["id"])
    else:
        if _quiet_since is None:
            _quiet_since = time.monotonic()
        needed = QUIET_AFTER_FIX if incident["status"] == "fixing" else QUIET
        if time.monotonic() - _quiet_since >= needed:
            _quiet_since = None
            status = "recovered" if incident["status"] == "fixing" else "resolved"
            store.update(incident["id"], status=status, closed=store.now())
            store.audit("system", status, f"No alerts for {needed} seconds", incident["id"])
            return

    if incident["status"] == "open" and _age(incident["opened"]) >= SETTLE:
        answer = diagnosis.diagnose(store.get(incident["id"]))
        waiting = answer["fix"] != "none" and cluster.available()
        store.update(incident["id"], diagnosis=answer, status="awaiting" if waiting else "monitoring")
        store.audit(answer["source"], "diagnosed", f"{answer['cause']} Suggested fix: {answer['fix']}", incident["id"])
    elif incident["status"] == "fixing" and incident["fix_started"] and _age(incident["fix_started"]) > FIX_TIMEOUT:
        store.update(incident["id"], status="failed", closed=store.now())
        store.audit("system", "not recovered", f"Alerts still firing {FIX_TIMEOUT}s after the fix", incident["id"])


def approve(incident_id, actor):
    """Run the stored suggestion. Returns an error message, or None."""
    if not store.transition(incident_id, "awaiting", "fixing"):
        return "This incident is not waiting for approval."
    store.update(incident_id, fix_started=store.now())
    fix = store.get(incident_id)["diagnosis"]["fix"]
    store.audit(actor, "approved", fix, incident_id)
    try:
        if fix == "restart_testapp":
            cluster.restart()
            detail = "Pods are being replaced"
        else:
            before = cluster.replicas()
            cluster.scale(before + 1)
            detail = f"Replicas {before} -> {min(before + 1, cluster.MAX_REPLICAS)}"
    except requests.RequestException as exc:
        log.error("Fix failed: %s", exc)
        store.update(incident_id, status="failed", closed=store.now())
        store.audit("system", "fix failed", "Kubernetes refused or did not answer", incident_id)
        return "The fix could not be started."
    store.audit("system", "fix started", detail, incident_id)
    return None


def reject(incident_id, actor):
    if not store.transition(incident_id, "awaiting", "monitoring"):
        return "This incident is not waiting for approval."
    store.audit(actor, "rejected", store.get(incident_id)["diagnosis"]["fix"], incident_id)
    return None


def watch():
    while True:
        try:
            tick()
        except metrics.MetricsUnavailable as exc:
            log.warning("Cannot check alerts: %s", exc)
        except Exception:
            log.exception("Incident check failed")
        time.sleep(POLL)


def start():
    threading.Thread(target=watch, daemon=True, name="incidents").start()
