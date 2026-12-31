"""Regression checks. Run with python -m unittest tests.test_ticket_recovery."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from recovery_lab.service import LocalService
from recovery_lab.study import run_case, POLICIES, SCENARIOS, ROOT, summarize
from state_aware_runtime.durable_ticket import TicketRuntime, connect
from my_first_check import sensor_ok


class TicketTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name)

    def once(self, policy, scenario):
        return run_case(self.path / f"{scenario}-{policy}", policy, scenario)

    def fresh(self):
        service = LocalService(self.path)
        service.initialize()
        rt = TicketRuntime(self.path, service, sensor_ok)
        rt.initialize("op-1", "guarded")
        return rt

    def test_late_or_wrong_input_preserves_previous_version(self):
        rt = self.fresh()
        self.assertTrue(rt.publish(0, [(27,94)], [2]))
        previous = rt.read()
        self.assertFalse(rt.publish(0, [(36,94)], [3]))
        self.assertFalse(rt.publish(1, [(27,94)], [3]))
        self.assertFalse(rt.publish(1, [(35,79)], [False]))
        self.assertEqual(rt.read(), previous)
        with connect(self.path/"service.sqlite") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM tickets").fetchone()[0], 0)

    def test_after_send_crash_reproduces_duplicate(self):
        retry, trace = self.once("retry", "crash_after")
        self.assertEqual(trace["exit_code"], 72)
        self.assertEqual(trace["before_recovery"]["stage"], "pending")
        self.assertEqual((retry["tickets"],retry["false_success"]), (2,1))
        guard, audit = self.once("guarded", "crash_after")
        self.assertEqual((guard["tickets"],guard["writes"],guard["verified"]), (1,1,1))
        self.assertTrue(audit["journal"][-2]["matches"])

    def test_same_local_state_different_service_outcomes(self):
        before, a = self.once("guarded", "crash_before")
        after, b = self.once("guarded", "crash_after")
        self.assertEqual(a["before_recovery"], b["before_recovery"])
        self.assertEqual(a["journal"][:3], b["journal"][:3])
        self.assertEqual([a["journal"][3]["status"],b["journal"][3]["status"]], ["absent_final","found"])
        self.assertEqual((before["verified"],after["verified"]), (1,1))

    def test_changed_payload_blocks_false_completion(self):
        old, _ = self.once("lookup", "revised_after")
        self.assertEqual(old["false_success"],1)
        for method in ("guarded","keyed"):
            row, info = self.once(method, "revised_after")
            self.assertEqual((row["conflict"],row["stale_ticket"],row["tickets"]), (1,1,1))
            self.assertEqual(info["expected"]["version"], 2)
            self.assertEqual(info["tickets"][0]["body"]["version"], 1)

    def test_current_report_after_confirmed_absence(self):
        row, trace = self.once("guarded", "revised_before")
        self.assertEqual((row["verified"], row["tickets"]), (1,1))
        self.assertEqual(trace["tickets"][0]["body"]["version"], 2)

    def test_unknown_or_partial_evidence_is_not_absence(self):
        for fault in ("unknown_absent", "unknown_present", "id_only"):
            row, _ = self.once("guarded", fault)
            self.assertEqual((row["unresolved"],row["writes"],row["verified"]), (1,1,0))

    def test_idempotent_key_works_from_first_attempt(self):
        row, trace = self.once("keyed","unknown_present")
        self.assertEqual((row["writes"],row["tickets"],row["verified"]),(2,1,1))
        self.assertEqual(len(trace["tickets"]),1)

    def test_second_recovery_is_noop(self):
        _, _ = self.once("guarded","crash_committed")
        folder = self.path / "crash_committed-guarded"
        rt = TicketRuntime(folder, LocalService(folder), sensor_ok)
        self.assertEqual(rt.recover(), "done")
        self.assertEqual(rt.recover(), "done")
        with connect(folder/"service.sqlite") as db:
            self.assertEqual(db.execute("SELECT count(*) FROM calls").fetchone()[0], 1)

    def test_no_duplicate_request_on_conflict(self):
        rt = self.fresh()
        self.assertTrue(rt.publish(0, [(27,94)], [2]))
        rt.service.initial = "lost"
        self.assertEqual(rt.start(), "pending")
        self.assertTrue(rt.publish(1, [(36,94)], [3]))
        self.assertEqual(rt.recover(),"conflict")
        self.assertEqual(rt.recover(),"conflict")
        self.assertEqual(rt.read()[0]["attempts"],1)

    def test_matrix(self):
        with (ROOT/"recovery_results"/"trials.csv").open(newline="") as f:
            raw = list(csv.DictReader(f))
        key = {(r["size"],r["seed"],r["scenario"],r["policy"]) for r in raw}
        self.assertEqual(len(key), len(raw))
        self.assertEqual(len(key), 15 * len(SCENARIOS) * len(POLICIES))
        self.assertEqual(sum(int(r["worker_exit"]) for r in raw),375)
        data = [{k: v if k in ("decision","policy","scenario") else int(v)
                 for k,v in r.items()} for r in raw]
        with (ROOT/"recovery_results"/"summary.csv").open(newline="") as f:
            saved = list(csv.DictReader(f))
        self.assertEqual(saved, [{k:str(v) for k,v in r.items()} for r in summarize(data)])
        for row in data:
            self.assertEqual(sum(row[k] for k in ("verified","false_success","unresolved","conflict")),1)
            self.assertLessEqual(row["writes"]+row["reads"], 3)
            if row["scenario"] == "clean":
                self.assertEqual(row["verified"], 1)

