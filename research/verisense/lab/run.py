"""Run the same workload under matched policies, retaining file evidence for inspection."""
from __future__ import annotations
import json
from pathlib import Path
from collections import defaultdict
from tempfile import TemporaryDirectory
from state_aware_runtime.config import RecoveryPolicy, RuntimeConfig
from state_aware_runtime.firewall import EnvironmentCheck
from state_aware_runtime.partition_recovery import PartitionLog
from state_aware_runtime.runtime import StatefulRuntime
from benchmarks.workflows import Case, Script, StreamTool
from benchmarks.oracle import correct
from .guard import inspect_files

# The new rule and learned checks operate on the same replay as 'full'.
METHODS = {"select":"select", "full":"rebuild", "rules":"rebuild", "tree":"rebuild"}


class ObservedLog(PartitionLog):
    def __init__(self, *args):
        super().__init__(*args)
        self.produced = []
        self.snapshots = {}

    def append(self, i, value):
        super().append(i, value)
        self.produced.append(value)

    def snapshot(self):
        rows = defaultdict(list)
        for name in self.names:
            f = self.out / name
            if f.exists():
                for line in f.read_text(encoding="utf8").splitlines():
                    index, v = json.loads(line)
                    rows[index].append(v)
        return [rows[i] if len(rows[i]) > 1 else rows[i][0] if rows[i] else None
                for i in range(self.cursor)]

    def save(self, session, keep_bytes):
        super().save(session, keep_bytes)
        self.snapshots["saved"] = self.snapshot()

    def recover(self, method, produce):
        self.snapshots["damaged"] = self.snapshot()
        ok = super().recover(method, produce)
        self.snapshots["restored"] = self.snapshot()
        return ok


class LabTool(StreamTool):
    log_class = ObservedLog


def variant(case, policy, root):
    if policy == "tree" and case.domain != "sensor":
        raise ValueError("ML checker requires sensor input")
    cfg = RuntimeConfig(workspace_dir=root/"out", state_dir=root/"state",
                        log_dir=root/"logs", recovery_policy=RecoveryPolicy(enable_auto_checkpoint=False))
    runtime = StatefulRuntime(cfg)
    tool = LabTool(case, METHODS[policy], root, str(cfg.session_id))
    audit = {"checked":0, "flagged":[], "guard":None}
    def check(out, state):
        passed, flagged, n = inspect_files(out, case.domain, tool.inputs, policy == "tree")
        audit.update(checked=n, flagged=flagged, guard=passed)
        return passed
    for description, predicate in [
            ("Count", lambda ws, st: st.get("count") == case.steps),
            ("Recovery", lambda ws, st: tool.resumed and tool.boundary_ok),
            ("Receipt", lambda ws, st: tool.log.agrees())]:
        runtime.firewall.register_check(EnvironmentCheck(description=description,check_fn=predicate))
    if policy in {"tree", "rules"}:
        runtime.firewall.register_check(EnvironmentCheck(description=policy,check_fn=check))
    result = runtime.run(Script(case), tool, f"Emit {case.steps} {case.domain} records")
    if tool.error:
        raise tool.error
    if (result.total_actions != case.steps or not tool.resumed or
            runtime.get_metrics().completion_claims != 1 or
            (policy in {"tree", "rules"} and audit["guard"] is None)):
        raise RuntimeError("incomplete run")
    # This independently implemented grader is called only after the acceptance decision.
    valid = correct(tool.log.out, case.domain, tool.inputs)
    return dict(accepted=bool(result.success), valid=valid, actions=result.total_actions,
                receipt=tool.log.agrees(), replay=tool.log.replayed, bytes=tool.log.written_bytes,
                files=tool.log.repaired_files, final=tool.log.snapshot(),
                produced=tool.log.produced, **tool.log.snapshots, **audit)


def compare(case, root=None, *, use_tree=True):
    if root is None:
        with TemporaryDirectory(prefix="verisense-compare-") as d:
            return compare(case, Path(d), use_tree=use_tree)
    runs = {p: variant(case, p, root/p) for p in METHODS
            if p != "tree" or (use_tree and case.domain == "sensor")}
    # A clean independent run of the existing grader's task specification is for
    # display only. This reference is never given to the acceptance checks.
    expected = display_targets(case)
    for name, row in runs.items():
        if row["valid"] != (expected == row["final"]):
            raise RuntimeError("Display and external grader disagree")
        if name in ("tree", "rules") and row["final"] != runs["full"]["final"]:
            raise RuntimeError("Matched post-replay artifacts are different")
    return {"input":case.inputs(), "cut":case.cut, "expected":expected, "runs":runs}


def display_targets(case):
    def calc(a,b):
        if case.domain == "sensor":
            return ((0,2),(1,3))[a > 35][b >= 80]
        if case.domain == "orders":
            return (a*b*90)//100 if a>=5 else a*b
        return b - min(a,b)
    return [calc(a,b) for a,b in case.inputs()]
