import json
from random import Random
import pytest

from benchmarks.local_judge import decide, prompt
from benchmarks.workflows import Case, POLICIES, run_one, trial
from benchmarks.run_experiment import design, validate
from state_aware_runtime.config import RecoveryStrategy, RuntimeConfig, SubtaskContract
from state_aware_runtime.firewall import EnvironmentCheck
from state_aware_runtime.mea_loop import Auditor, MEALoop
from state_aware_runtime.partition_recovery import PartitionLog, read_receipt
from state_aware_runtime.runtime import StatefulRuntime
from state_aware_runtime.state_store import StateStore, StateTree


def cfg(root):
    return RuntimeConfig(workspace_dir=root/"out", state_dir=root/"state", log_dir=root/"audit")


@pytest.mark.parametrize("p", POLICIES)
def test_clean_all(p):
    r = run_one((Case("stock", 10, 1, "clean"), p))
    assert r["correct_accept"] == 1 and r["actions"] == 10


@pytest.mark.parametrize("fault,policy,outcome", [
    ("overwrite", "logical", "false_accept"), ("delete", "select_verify", "correct_accept"),
    ("multi", "delta_verify", "correct_accept"), ("duplicate", "verify_only", "correct_reject"),
    ("spacing", "byte_guard", "false_reject"), ("spacing", "select_verify", "correct_accept"),
    ("before", "full_copy", "false_accept"), ("before", "delta_verify", "correct_reject"),
    ("before", "select_verify", "correct_accept"), ("late", "probe_1", "correct_reject"),
    ("tool", "select_verify", "false_accept"), ("tool", "rebuild_verify", "correct_accept"),
    ("persistent", "rebuild_verify", "false_accept")])
def test_effects(fault, policy, outcome):
    assert run_one((Case("orders", 50, 3, fault), policy))[outcome] == 1


def test_all_transient_positions(tmp_path):
    c = Case("sensor", 50, 2, "tool")
    rows = [trial(c, "probe_4", tmp_path / str(i), i) for i in range(c.cut)]
    assert sum(r["correct_accept"] for r in rows) == min(c.cut, 16)
    assert all(r["probes"] == 16 for r in rows)


def test_100_steps_and_probes():
    r = run_one((Case("sensor", 100, 4, "tool"), "probe_1"))
    assert r["actions"] == 100 and r["probes"] == 4


def test_corrupt_copy_fails(tmp_path):
    log = PartitionLog(tmp_path/"out", tmp_path/"cp")
    log.append(0, 101)
    log.save("session", True)
    (log.out/log.names[0]).unlink()
    (log.directory/"copies"/log.names[0]).write_bytes(b"broken")
    with pytest.raises(ValueError):
        log.recover("delta", lambda i: 1)
    assert not log.agrees()


def test_non_replayable_source_rejected(tmp_path):
    log = PartitionLog(tmp_path/"out", tmp_path/"cp")
    log.append(0, 1)
    log.save("session", False)
    (log.out/log.names[0]).unlink()
    assert not log.recover("select", lambda i: 2)
    with pytest.raises(ValueError):
        log.sample_and_repair(lambda i: 1, 1, Random(0))


def test_bad_format_and_types(tmp_path):
    for data in [b"[1,true]", b"[1,1.0]", b"[1]", b"bad json", b"[1,2,3]"]:
        (tmp_path/"test").write_bytes(data)
        assert read_receipt(tmp_path/"test") is None


def test_checkpoint_outside_outputs(tmp_path):
    with pytest.raises(ValueError):
        PartitionLog(tmp_path/"x", tmp_path/"x"/"cp")


def test_reject_false_or_missing_fact(tmp_path):
    a = Auditor(cfg(tmp_path))
    for state in [{}, {"test": 1}, {"ready": False}, {"ready": 1}, {"ready": "true"}]:
        assert not a._check_postcondition("ready = true", state)
    assert a._check_postcondition("ready = true", {"ready": True})
    assert not a._check_postcondition("output exists", {"unrelated": 1})


def test_resume_keeps_branch(tmp_path):
    from benchmarks.workflows import Script, StreamTool
    c = Case("sensor", 10, 2, "clean")
    runtime = StatefulRuntime(cfg(tmp_path))
    old = StateTree({"old": 5})
    old.grow(SubtaskContract(objective="previous"))
    StateStore(tmp_path/"state").save(old, "prior")
    tool = StreamTool(c, "select", tmp_path, "prior")
    runtime.firewall.register_check(EnvironmentCheck(check_fn=lambda w,s: s["count"]==10))
    runtime.firewall.register_check(EnvironmentCheck(check_fn=lambda w,s: tool.log.agrees()))
    out = runtime.run(Script(c), tool, "resume", resume_session_id="prior")
    saved = StateStore(tmp_path/"state").load("prior")
    assert out.success and saved.total_nodes == 3
    assert saved.get_active_node().state_data == {"old": 5, "count": 10}


def test_rollback_callback_once(tmp_path):
    from benchmarks.workflows import Script, StreamTool
    c = Case("sensor", 10, 0, "clean")
    config = cfg(tmp_path)
    config.ensure_dirs()
    tool = StreamTool(c, "logical", tmp_path, "trial")
    loop = MEALoop(config)
    n = []
    def callback(result):
        n.append(1)
        return RecoveryStrategy.ROLLBACK, {}
    loop.set_on_recovery_needed(callback)
    loop.register_audit_check(lambda state, task: (False, "stop"))
    out = loop.run(Script(c), tool, "test")
    assert not out.success and len(n) == 1


def test_validate_bad_design():
    with pytest.raises(ValueError):
        validate([], True)
    assert len(list(design())) == 4500


def test_optional_model_is_blind_and_validates(tmp_path):
    c = Case("stock", 10, 1, "before")
    trial(c, "delta_verify", tmp_path)
    query = prompt(c, tmp_path/"out")
    assert all(x not in query for x in ("before", "delta_verify", "oracle", "accepted"))
    def stub(path, req):
        assert path == "/api/chat"
        return {"message": {"content": '{"valid":false}'}, "done": True}
    assert decide("test", query, 5, stub)["judge"] is False
    assert decide("test", query, 5, lambda *x: {"message":{"content":"unknown"}})["judge"] is None
