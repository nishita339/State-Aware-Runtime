"""A second SQLite file simulates a ticket backend. It has NO network or other service."""
from state_aware_runtime.durable_ticket import connect


class LocalService:
    def __init__(self, folder, initial="normal", evidence="full"):
        self.path = folder / "service.sqlite"
        self.initial = initial
        self.evidence = evidence

    def initialize(self):
        with connect(self.path) as db:
            db.executescript("""
                CREATE TABLE tickets (ticket INTEGER PRIMARY KEY, op TEXT, body TEXT, key_id TEXT UNIQUE);
                CREATE TABLE calls (seq INTEGER PRIMARY KEY, verb TEXT, result TEXT);
            """)

    def create(self, op, body, keyed):
        fault, self.initial = self.initial, "normal"
        result, receipt = "ok", None
        with connect(self.path) as db:
            db.execute("BEGIN IMMEDIATE")
            if fault != "drop":
                prior = (db.execute("SELECT * FROM tickets WHERE key_id=?", (op,)).fetchone()
                         if keyed else None)
                if prior is not None:
                    if prior["body"] == body:
                        receipt = prior["ticket"]
                    else:
                        result = "conflict"
                else:
                    receipt = db.execute("INSERT INTO tickets(op,body,key_id) VALUES(?,?,?)",
                                         (op, body, op if keyed else None)).lastrowid
            db.execute("INSERT INTO calls(verb,result) VALUES('write',?)",
                       (fault if fault != "normal" else result,))
        # The database transaction is closed before the caller sees any acknowledgement.
        if fault in ("drop", "lost"):
            raise TimeoutError("Simulated acknowledgement missing")
        return result, receipt

    def lookup(self, op):
        with connect(self.path) as db:
            rows = list(db.execute("SELECT * FROM tickets WHERE op=?", (op,)))
            if self.evidence == "unavailable" or len(rows) > 1:
                answer = ("unknown", None, None)
            elif not rows:
                # This toy service is synchronous. No earlier calls remain in flight.
                answer = ("absent_final", None, None)
            else:
                answer = ("found", rows[0]["ticket"],
                          None if self.evidence == "id_only" else rows[0]["body"])
            db.execute("INSERT INTO calls(verb,result) VALUES('read',?)", (answer[0],))
            return answer

