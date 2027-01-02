"""A fresh manager shares only the on-disk checkpoint with the first manager."""
import asyncio
import json

import pytest

from state_aware_runtime.config import ActionProposal, ActionResult
from state_aware_runtime.firewall import CompletionClaim
from state_aware_runtime.server.config import ServerConfig
from state_aware_runtime.server.state_manager import DistributedStateManager
from state_aware_runtime.server.ws_manager import WebSocketManager
from state_aware_runtime.state_store import StateStore, StateTree


def manager(tmp_path):
    cfg = ServerConfig(storage_dir=tmp_path / "state", log_dir=tmp_path / "logs",
                       workspace_dir=tmp_path / "workspace")
    cfg.ensure_directories()
    return DistributedStateManager(cfg, WebSocketManager())


@pytest.mark.asyncio
async def test_reload_completed_session(tmp_path):
    server = manager(tmp_path)
    ctx = await server.create_session(
        "Review 100 sensor outputs", "research_demo", max_drift_score=0.18,
        episodic_decay_rate=0.05, enable_auto_checkpoint=False, initial_state={"count": 100},
    )
    sid = ctx.session_id
    await server.commit_action_result(
        sid, ActionProposal(action_id="a1", tool_name="count"),
        ActionResult(action_id="a1", success=True, output="Counted",
                     state_diff={"checked_count": 100}, tokens_used=150),
    )
    claim = CompletionClaim(subtask_id="final", claimed_evidence={"checked_count": 100}, agent_confidence=0.99)
    assert (await server.verify_completion_claim(sid, claim))[-1]
    other = manager(tmp_path)
    a, b = await asyncio.gather(other.get_session(sid), other.get_session(sid))
    assert a is b
    assert (a.tenant_id, a.objective, a.created_at) == ("research_demo", ctx.objective, ctx.created_at)
    assert (a.status, a.completion_verified, a.total_actions, a.total_tokens) == ("completed", True, 1, 150)
    assert a.state_tree.root.state_data == {"count": 100, "checked_count": 100}
    assert a.config.contract_policy.max_drift_score == 0.18
    assert a.config.memory_policy.episodic_decay_rate == 0.05
    assert a.config.recovery_policy.enable_auto_checkpoint is False


@pytest.mark.asyncio
async def test_reload_active_and_legacy_tree(tmp_path):
    server = manager(tmp_path)
    ctx = await server.create_session("Check", initial_state={"done": True})
    other = manager(tmp_path)
    restored = await other.get_session(ctx.session_id)
    assert restored.status == "active"
    assert not restored.completion_verified
    claim = CompletionClaim(subtask_id="final", claimed_evidence={"done": True}, agent_confidence=0.99)
    assert (await other.verify_completion_claim(ctx.session_id, claim))[-1]
    tree = StateTree()
    tree.root.add_action({}, {"tokens_used": 12})
    tree.root.mark_verified()
    server.state_store.save(tree, "legacy")
    legacy = await other.get_session("legacy")
    assert (legacy.total_actions, legacy.total_tokens, legacy.status) == (1, 12, "completed")
    assert await other.get_session("absent") is None


def test_interrupted_write_keeps_previous_snapshot(tmp_path, monkeypatch):
    store = StateStore(tmp_path)
    tree = StateTree()
    tree.root.state_data = {"count": 1}
    store.save(tree)
    tree.root.state_data["count"] = 2

    def fail(*args, **kwargs):
        raise OSError("interrupted")

    monkeypatch.setattr(json, "dump", fail)
    with pytest.raises(OSError):
        store.save(tree)
    assert store.load().root.state_data == {"count": 1}
    assert not list(tmp_path.glob(".checkpoint-*"))
