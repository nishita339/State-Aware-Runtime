"""Post-decision grader. No method, injected fault label or runtime validator as input."""
import json
import sqlite3
from contextlib import closing


def inspect(folder, op, latest, revision):
    expected = {"version": revision,
                "alerts": [((0, 2), (1, 3))[temp > 35][hum >= 80] for temp, hum in latest]}
    with closing(sqlite3.connect(folder / "runtime.sqlite")) as db:
        stage, current, receipt, local_op = db.execute(
            "SELECT stage,version,receipt,op FROM task").fetchone()
        source, body = db.execute("SELECT source,body FROM reports WHERE version=?",
                                  (current,)).fetchone()
        journal = [{"event": k, **json.loads(d)} for k, d in
                   db.execute("SELECT kind,details FROM journal ORDER BY seq")]
    with closing(sqlite3.connect(folder / "service.sqlite")) as db:
        tickets = [{"ticket": t, "op": o, "body": json.loads(b)} for t, o, b in
                   db.execute("SELECT ticket,op,body FROM tickets ORDER BY ticket")]
        calls = list(db.execute("SELECT verb,result FROM calls ORDER BY seq"))
    def equal(a, b):
        return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    local_ok = (equal(json.loads(body), expected) and current == revision and
                local_op == op and equal(json.loads(source), latest))
    accurate = (len(tickets) == 1 and tickets[0]["op"] == op and
                equal(tickets[0]["body"], expected))
    done = stage == "done"
    passed = done and local_ok and accurate and receipt == tickets[0]["ticket"]
    metrics = dict(decision=stage, verified=int(passed), false_success=int(done and not passed),
                   unresolved=int(stage == "unresolved"), conflict=int(stage == "conflict"),
                   duplicate_run=int(len(tickets) > 1), extra_tickets=max(0, len(tickets)-1),
                   stale_ticket=int(any(not equal(t["body"], expected) for t in tickets)),
                   tickets=len(tickets), writes=sum(kind == "write" for kind, _ in calls),
                   reads=sum(kind == "read" for kind, _ in calls))
    if sum(metrics[k] for k in ("verified","false_success","unresolved","conflict")) != 1:
        raise ValueError("Unexpected or unfinished decision")
    return metrics, dict(expected=expected, journal=journal, tickets=tickets, provider_calls=calls)

