"""Matched, local, scripted VeriSense AI workflows. Each action consumes one source event."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

from state_aware_runtime.config import (ActionProposal, ActionResult, RecoveryPolicy,
                                        RuntimeConfig, SubtaskContract)
from state_aware_runtime.firewall import EnvironmentCheck
from state_aware_runtime.partition_recovery import PartitionLog
from state_aware_runtime.runtime import StatefulRuntime

from .oracle import correct

DOMAINS = ("sensor", "orders", "stock")
FAULTS = ("clean", "spacing", "overwrite", "delete", "duplicate", "multi",
          "before", "late", "tool", "persistent")
# recovery method, require final receipts
POLICIES = {"logical": ("logical", False), "byte_guard": ("guard", False),
            "full_copy": ("full", False), "delta_copy": ("delta", False),
            "verify_only": ("logical", True), "delta_verify": ("delta", True),
            "select_verify": ("select", True), "probe_1": ("select", True),
            "probe_4": ("select", True), "rebuild_verify": ("rebuild", True)}
PROBES = {"probe_1": 1, "probe_4": 4}


@dataclass(frozen=True)
class Case:
    domain: str
    steps: int
    seed: int
    fault: str

    def __post_init__(self):
        if self.domain not in DOMAINS or self.fault not in FAULTS or not 6 <= self.steps <= 500:
            raise ValueError("unknown workload or horizon")

    @property
    def cut(self):
        return max(4, self.steps * (3 + self.seed % 5) // 10)

    def inputs(self):
        rng = Random(f"{self.domain}/{self.seed}/{self.steps}")
        bounds = {"sensor": ((18, 46), (30, 99)), "orders": ((1, 12), (50, 5000)),
                  "stock": ((0, 30), (1, 35))}[self.domain]
        return tuple((rng.randint(*bounds[0]), rng.randint(*bounds[1])) for _ in range(self.steps))


class Script:
    def __init__(self, case):
        self.case, self.next = case, 0

    def plan_subtasks(self, objective, current_state, history_summary):
        return [SubtaskContract(objective=objective, max_actions=self.case.steps,
                                postconditions=[f"count = {self.case.steps}"],
                                verification_criteria=[f"count = {self.case.steps}"])]

    def propose_action(self, subtask, context):
        action = ActionProposal(action_type="tool_call", tool_name="emit",
                                parameters={"index": self.next})
        self.next += 1
        return action

    def claim_completion(self, subtask, state):
        return {"completed": self.next == self.case.steps}


class StreamTool:
    log_class = PartitionLog

    def __init__(self, case, method, root: Path, session: str, budget: int = 0):
        self.budget = budget
        self.case, self.method, self.session = case, method, session
        self.inputs = case.inputs()
        self.log = self.log_class(root / "out", root / "boundary")
        self.boundary_ok = True
        self.resumed = False
        self.error = None
        self.target = (case.seed * 3 + case.steps) % 4

    def produce(self, i):
        bias = int(i == self.target and self.case.fault == "persistent")
        return self._transform(i) + bias

    def _transform(self, i):
        a, b = self.inputs[i]
        if self.case.domain == "sensor":
            return int(a > 35) | (int(b >= 80) << 1)
        if self.case.domain == "orders":
            return a * b * (9 if a >= 5 else 10) // 10
        return max(0, b - a)

    def mutate(self, fault):
        path = self.log.out / self.log.name(self.target)
        if fault == "delete":
            path.unlink()
        elif fault == "duplicate":
            duplicate = path.read_bytes().splitlines(keepends=True)[0]
            with path.open("ab") as f:
                f.write(duplicate)
        elif fault == "spacing":
            path.write_bytes(path.read_bytes().replace(b",", b",  "))
        elif fault in {"before", "overwrite", "late", "multi"}:
            for d in range(2 + self.case.seed % 3 if fault == "multi" else 1):
                p = self.log.out / self.log.name(self.target + d)
                lines = p.read_bytes().splitlines(keepends=True)
                key, value = json.loads(lines[0])
                lines[0] = f"[{key},{value + 1}]\n".encode("ascii")
                p.write_bytes(b"".join(lines))

    def execute(self, action):
        try:
            i = action.parameters["index"]
            value = self.produce(i)
            if i == self.target and self.case.fault == "tool":
                value += 1  # one transient computation error, recorded as normal
            self.log.append(i, value)
            if self.log.cursor == self.case.cut:
                if self.case.fault == "before":
                    self.mutate("before")
                self.log.save(self.session, self.method in {"full", "delta"})
                if self.case.fault not in {"before", "late", "tool", "clean"}:
                    self.mutate(self.case.fault)
                self.boundary_ok = self.log.recover(self.method, self.produce)
                if self.budget and self.boundary_ok:
                    key = f"probe/{self.case.domain}/{self.case.steps}/{self.case.seed}"
                    self.log.sample_and_repair(self.produce, self.budget, Random(key))
                self.resumed = True
            if self.log.cursor == self.case.steps and self.case.fault == "late":
                self.mutate("late")
            return ActionResult(action_id=action.action_id, success=True, output="event handled",
                                state_diff=self.get_environment_state())
        except Exception as exc:
            # VeriSense AI catches tool errors for recovery. Preserve unexpected experiment errors.
            self.error = exc
            raise

    def get_environment_state(self):
        return {"count": self.log.cursor}


def trial(case: Case, policy: str, root: Path, transient_index: int | None = None) -> dict:
    method, verify = POLICIES[policy]
    cfg = RuntimeConfig(workspace_dir=root / "out", state_dir=root / "state",
                        log_dir=root / "audit", recovery_policy=RecoveryPolicy(
                            enable_auto_checkpoint=False))
    runtime = StatefulRuntime(cfg)
    tool = StreamTool(case, method, root, str(cfg.session_id), PROBES.get(policy, 0))
    if transient_index is not None:
        if case.fault != "tool" or not 0 <= transient_index < case.cut:
            raise ValueError("bad position for transient error")
        tool.target = transient_index
    runtime.firewall.register_check(EnvironmentCheck(
        description="All expected actions ran", check_fn=lambda ws, st: st.get("count") == case.steps))
    runtime.firewall.register_check(EnvironmentCheck(
        description="Recovery boundary accepted", check_fn=lambda ws, st: tool.resumed and tool.boundary_ok))
    if verify:
        runtime.firewall.register_check(EnvironmentCheck(
            description="Outputs match ordered tool receipts",
            check_type="file_content", check_fn=lambda ws, st: tool.log.agrees()))
    result = runtime.run(Script(case), tool, f"Process {case.steps} {case.domain} events")
    if tool.error:
        raise tool.error
    if (result.total_actions != case.steps or not tool.resumed or
            tool.log.cursor != case.steps or runtime.get_metrics().completion_claims != 1):
        raise RuntimeError(f"Invalid trial {case} {policy}: {result.error}")
    # The grader is evaluated only AFTER the runtime has made its final decision.
    valid = correct(tool.log.out, case.domain, tool.inputs)
    accepted = bool(result.success)
    return {**asdict(case), "cut": case.cut, "policy": policy, "actions": result.total_actions,
            "valid": int(valid), "accepted": int(accepted),
            "correct_accept": int(accepted and valid), "false_accept": int(accepted and not valid),
            "false_reject": int(not accepted and valid), "correct_reject": int(not accepted and not valid),
            "prefix_replayed": tool.log.replayed, "probes": tool.log.probes,
            "probe_hits": tool.log.probe_hits, "extra_evals": tool.log.replayed + tool.log.probes,
            "files_rewritten": tool.log.repaired_files,
            "copy_bytes": tool.log.saved_bytes, "rewrite_bytes": tool.log.written_bytes}


def run_one(pair):
    with TemporaryDirectory(prefix="verisense-study-") as root:
        return trial(*pair, Path(root))
