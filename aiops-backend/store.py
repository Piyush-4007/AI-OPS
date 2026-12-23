"""Incidents and the audit log, in SQLite."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    id INTEGER PRIMARY KEY, status TEXT NOT NULL, opened TEXT NOT NULL, closed TEXT, fix_started TEXT,
    alerts TEXT NOT NULL, diagnosis TEXT);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY, time TEXT NOT NULL, actor TEXT NOT NULL, event TEXT NOT NULL, detail TEXT, incident INTEGER);
CREATE TABLE IF NOT EXISTS usage (day TEXT, kind TEXT, count INTEGER NOT NULL, PRIMARY KEY (day, kind));
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _run(sql, args=()):
    with closing(sqlite3.connect(config.DATABASE, timeout=10)) as db, db:
        db.row_factory = sqlite3.Row
        cursor = db.execute(sql, args)
        return cursor.fetchall(), cursor.rowcount, cursor.lastrowid


def init():
    with closing(sqlite3.connect(config.DATABASE, timeout=10)) as db, db:
        db.executescript(SCHEMA)


def audit(actor, event, detail="", incident=None):
    _run("INSERT INTO audit (time, actor, event, detail, incident) VALUES (?,?,?,?,?)", (now(), actor, event, detail, incident))


def audit_log(incident=None):
    where, args = ("WHERE incident = ?", (incident,)) if incident else ("", ())
    return [dict(r) for r in _run(f"SELECT * FROM audit {where} ORDER BY id DESC LIMIT 100", args)[0]]


def _incident(row):
    data = dict(row)
    data["alerts"] = json.loads(data["alerts"])
    data["diagnosis"] = json.loads(data["diagnosis"]) if data["diagnosis"] else None
    return data


def incidents(limit=20):
    return [_incident(r) for r in _run("SELECT * FROM incidents ORDER BY id DESC LIMIT ?", (limit,))[0]]


def get(incident):
    rows = _run("SELECT * FROM incidents WHERE id = ?", (incident,))[0]
    return _incident(rows[0]) if rows else None


def recent_fixes():
    """What was tried lately, so a diagnosis does not repeat a fix that did not help."""
    return [{"fix": i["diagnosis"]["fix"], "started": i["fix_started"], "result": i["status"], "closed": i["closed"],
             "alerts": [a["name"] for a in i["alerts"]]} for i in incidents(3) if i["fix_started"] and i["closed"]]


def open_incident():
    rows = _run("SELECT * FROM incidents WHERE closed IS NULL ORDER BY id DESC LIMIT 1")[0]
    return _incident(rows[0]) if rows else None


def create(alerts):
    incident = _run("INSERT INTO incidents (status, opened, alerts) VALUES ('open',?,?)", (now(), json.dumps(alerts)))[2]
    audit("system", "opened", ", ".join(a["message"] for a in alerts), incident)
    return get(incident)


def update(incident, **fields):
    for key in ("alerts", "diagnosis"):
        if key in fields:
            fields[key] = json.dumps(fields[key])
    names = ", ".join(f"{k} = ?" for k in fields)
    _run(f"UPDATE incidents SET {names} WHERE id = ?", (*fields.values(), incident))


def transition(incident, before, after):
    """Change the status only if it is still `before`, so two clicks cannot run a fix twice."""
    return _run("UPDATE incidents SET status = ? WHERE id = ? AND status = ? AND closed IS NULL", (after, incident, before))[1] == 1


def reserve(kind, limit):
    """Count one use today. False when the daily limit is reached."""
    day = now()[:10]
    _run("INSERT OR IGNORE INTO usage VALUES (?,?,0)", (day, kind))
    return _run("UPDATE usage SET count = count + 1 WHERE day = ? AND kind = ? AND count < ?", (day, kind, limit))[1] == 1
