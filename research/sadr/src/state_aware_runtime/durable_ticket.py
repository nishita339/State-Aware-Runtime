"""One-writer research adapter. All service operations in this lab are local simulations.

There is deliberately no distributed transaction. Local events and decisions share a
transaction. A service call happens only AFTER the intent transaction has committed.
This module never receives the study condition or the evaluator's ground truth.
"""
import json
import sqlite3
from contextlib import contextmanager

POLICIES = ("stop", "retry", "lookup", "guarded", "keyed")


@contextmanager
def connect(path):
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA synchronous=FULL")
        with db:
            yield db
    finally:
        db.close()


def event(db, kind, **details):
    db.execute("INSERT INTO journal(kind,details) VALUES(?,?)",
               (kind, json.dumps(details, sort_keys=True)))


def state(db):
    return dict(db.execute("SELECT * FROM task WHERE id=1").fetchone())


def codes(rows):
    return [int(t > 35) + 2 * int(h >= 80) for t, h in rows]


def payload(version, values):
    return json.dumps({"version": version, "alerts": values}, separators=(",", ":"))


class TicketRuntime:
    """An immutable report per revision, one operation per private workspace."""
    def __init__(self, folder, service, validator):
        self.path = folder / "runtime.sqlite"
        self.service = service
        self.validator = validator

    def initialize(self, op, policy):
        if policy not in POLICIES or not op or self.path.exists():
            raise ValueError("Expected a new workspace, known policy and operation ID")
        with connect(self.path) as db:
            db.executescript("""
                CREATE TABLE task (id INTEGER PRIMARY KEY CHECK(id=1), op TEXT UNIQUE,
                  policy TEXT, version INTEGER, stage TEXT, attempts INTEGER, receipt INTEGER);
                CREATE TABLE reports (version INTEGER PRIMARY KEY, source TEXT, body TEXT);
                CREATE TABLE journal (seq INTEGER PRIMARY KEY, kind TEXT, details TEXT);
            """)
            db.execute("INSERT INTO task VALUES(1,?,?,0,'new',0,NULL)", (op, policy))
            event(db, "initialized", operation=op, policy=policy)

    def publish(self, expected_version, rows, candidate):
        """Receive a trusted input snapshot and an untrusted alert proposal."""
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            s = state(db)
            if (type(expected_version) is not int or expected_version != s["version"] or
                    s["stage"] not in ("new", "ready", "pending")):
                event(db, "blocked_version_or_stage", expected=expected_version)
                return False
            if not rows or len(candidate) != len(rows) or not all(
                    self.validator(t, h, value) for (t, h), value in zip(rows, candidate)):
                event(db, "blocked_invalid_report")
                return False
            version = expected_version + 1
            db.execute("INSERT INTO reports VALUES(?,?,?)",
                       (version, json.dumps(rows), payload(version, candidate)))
            # A new report cannot erase uncertainty about a previous dispatch.
            stage = "pending" if s["stage"] == "pending" else "ready"
            db.execute("UPDATE task SET version=?, stage=? WHERE id=1", (version, stage))
            event(db, "report_verified", version=version, n=len(rows))
            return True

    def read(self):
        with connect(self.path) as db:
            s = state(db)
            row = db.execute("SELECT body FROM reports WHERE version=?", (s["version"],)).fetchone()
            return s, row[0] if row else None

    def _finish(self, snapshot, stage, reason, receipt=None):
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if state(db) != snapshot or snapshot["stage"] != "pending":
                raise RuntimeError("Stale resolution. Leave the operation pending for review.")
            if stage == "done" and (type(receipt) is not int or receipt <= 0):
                raise ValueError("Missing receipt")
            db.execute("UPDATE task SET stage=?, receipt=? WHERE id=1", (stage, receipt))
            event(db, stage, reason=reason, receipt=receipt, version=snapshot["version"])
        return stage

    def _send(self, snapshot, hook):
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if state(db) != snapshot or snapshot["stage"] not in ("ready", "pending"):
                raise RuntimeError("Stale dispatcher")
            if snapshot["attempts"] >= 2:
                raise RuntimeError("Attempt budget exhausted")
            report = db.execute("SELECT * FROM reports WHERE version=?",
                                (snapshot["version"],)).fetchone()
            rows = json.loads(report["source"])
            alerts = json.loads(report["body"])["alerts"]
            if (not rows or len(rows) != len(alerts) or
                    payload(snapshot["version"], alerts) != report["body"] or
                    not all(self.validator(t, h, v) for (t, h), v in zip(rows, alerts))):
                raise RuntimeError("Report validation failed before dispatch")
            db.execute("UPDATE task SET stage='pending',attempts=attempts+1 WHERE id=1")
            s = state(db)
            event(db, "dispatch_intent", op=s["op"], attempt=s["attempts"], version=s["version"])
        hook("before")
        try:
            status, receipt = self.service.create(s["op"], report["body"], s["policy"] == "keyed")
        except TimeoutError:
            with connect(self.path) as db:
                event(db, "ack_missing")
            return "pending"
        hook("after")
        if status != "ok":
            return self._finish(s, "conflict", "provider rejected payload change")
        result = self._finish(s, "done", "write acknowledged", receipt)
        hook("committed")
        return result

    def start(self, hook=lambda point: None):
        s, _ = self.read()
        if s["stage"] != "ready":
            raise RuntimeError("Need an initial verified report")
        return self._send(s, hook)

    def recover(self):
        s, wanted = self.read()
        if s["stage"] != "pending":
            return s["stage"]
        if s["attempts"] >= 2:
            return self._finish(s, "unresolved", "attempt limit")
        if s["policy"] == "stop":
            return self._finish(s, "unresolved", "cannot confirm prior delivery")
        if s["policy"] in ("retry", "keyed"):
            return self._send(s, lambda point: None)
        status, receipt, body = self.service.lookup(s["op"])
        with connect(self.path) as db:
            event(db, "lookup", status=status, receipt=receipt,
                  body_seen=body is not None, matches=None if body is None else body == wanted)
        if status == "absent_final":
            return self._send(s, lambda point: None)
        if status != "found" or type(receipt) is not int or receipt <= 0:
            return self._finish(s, "unresolved", "no definitive evidence")
        if s["policy"] == "lookup":
            return self._finish(s, "done", "operation ID found", receipt)
        if body is None:
            return self._finish(s, "unresolved", "receipt without payload")
        if body != wanted:
            return self._finish(s, "conflict", "published ticket differs from active report")
        return self._finish(s, "done", "receipt and active report agree", receipt)

