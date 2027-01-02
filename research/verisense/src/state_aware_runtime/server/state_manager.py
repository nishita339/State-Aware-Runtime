"""
Distributed State & Session Manager.

Coordinates concurrent sessions, memory caches, contract verification,
and real-time notification dispatching.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from state_aware_runtime.config import (
    ActionProposal,
    ActionResult,
    ActionVerdict,
    CompletionVerdict,
    ContractPolicy,
    FirewallPolicy,
    MemoryPolicy,
    MemoryTier,
    MemoryVerdict,
    RecoveryPolicy,
    RuntimeConfig,
    SessionId,
    StatePhase,
    SubtaskContract,
)
from state_aware_runtime.contracts import BehavioralContract, ContractClause, ContractEngine
from state_aware_runtime.firewall import AntiFabricationFirewall, CompletionClaim, EnvironmentCheck
from state_aware_runtime.lineage import LineageEvent, LineageLogger
from state_aware_runtime.memory_governor import MemoryEntry, MemoryGovernor
from state_aware_runtime.recovery import RecoveryEngine
from state_aware_runtime.server.config import ServerConfig
from state_aware_runtime.server.ws_manager import WebSocketManager
from state_aware_runtime.state_store import StateStore, StateTree

logger = logging.getLogger(__name__)

__all__ = ["SessionContext", "DistributedStateManager"]


class SessionContext:
    """In-memory active execution context for a single agent session."""

    def __init__(
        self,
        session_id: str,
        tenant_id: str,
        objective: str,
        config: RuntimeConfig,
        ws_manager: WebSocketManager,
    ) -> None:
        self.session_id = session_id
        self.tenant_id = tenant_id
        self.objective = objective
        self.config = config
        self.ws_manager = ws_manager
        self.created_at = datetime.now(timezone.utc)
        self.last_accessed = datetime.now(timezone.utc)
        self.lock = asyncio.Lock()

        # Core Engines
        self.state_tree = StateTree()
        self.contract_engine = ContractEngine(config.contract_policy)
        self.memory_governor = MemoryGovernor(config.memory_policy)
        self.recovery_engine = RecoveryEngine(config.recovery_policy, config.state_dir / "checkpoints")
        self.firewall = AntiFabricationFirewall(config.firewall_policy, config.workspace_dir)
        self.lineage = LineageLogger(config.log_dir, session_id)

        # Metrics
        self.total_actions: int = 0
        self.total_tokens: int = 0
        self.status: str = "active"
        self.completion_verified: bool = False
        self.peak_drift: float = 0.0

    async def emit_event(self, event_type: str, actor: str, payload: dict[str, Any], severity: str = "info") -> None:
        """Write to lineage log and broadcast in real-time over WebSocket."""
        event = LineageEvent(
            session_id=self.session_id,
            event_type=event_type,
            actor=actor,
            node_id=str(self.state_tree.active_node_id),
            payload=payload,
            severity=severity,
        )
        self.lineage.emit(event)
        await self.ws_manager.broadcast_to_session(
            self.session_id,
            {
                "event_type": event_type,
                "session_id": self.session_id,
                "timestamp": event.timestamp.isoformat(),
                "actor": actor,
                "severity": severity,
                "payload": payload,
            },
        )


class DistributedStateManager:
    """
    Tracks sessions in one process and lazily reloads their snapshots.
    Shared storage alone does not synchronize multiple live workers.
    """

    def __init__(self, server_config: ServerConfig, ws_manager: WebSocketManager) -> None:
        self.config = server_config
        self.ws_manager = ws_manager
        self.state_store = StateStore(server_config.storage_dir)
        self._active_sessions: dict[str, SessionContext] = {}
        self._lock = asyncio.Lock()

    @property
    def active_session_count(self) -> int:
        return len(self._active_sessions)

    def _context(
        self, session_id: str, tenant_id: str, objective: str,
        max_drift_score: float, episodic_decay_rate: float, enable_auto_checkpoint: bool,
    ) -> SessionContext:
        """Install identical runtime policies for new and restored sessions."""
        runtime_config = RuntimeConfig(
            session_id=SessionId(value=session_id),
            workspace_dir=self.config.workspace_dir / session_id,
            state_dir=self.config.storage_dir,
            log_dir=self.config.log_dir,
            contract_policy=ContractPolicy(max_drift_score=max_drift_score),
            memory_policy=MemoryPolicy(episodic_decay_rate=episodic_decay_rate),
            recovery_policy=RecoveryPolicy(enable_auto_checkpoint=enable_auto_checkpoint),
            firewall_policy=FirewallPolicy(require_environment_verification=True, min_verification_checks=1),
        )
        runtime_config.ensure_dirs()

        ctx = SessionContext(
            session_id=session_id,
            tenant_id=tenant_id,
            objective=objective,
            config=runtime_config,
            ws_manager=self.ws_manager,
        )

        # Register default environment check for honest completion
        ctx.firewall.register_check(
            EnvironmentCheck(
                check_type="state_match",
                description="Default state progression check",
                check_fn=lambda ws, st: len(st) > 0,
            )
        )

        # Register default safety contract
        safety_contract = BehavioralContract(name="default_safety_policy")
        safety_contract.add_clause(
            ContractClause(
                clause_type="forbidden",
                description="Prevent destructive filesystem operations (rm -rf / drop table / format)",
                check_fn=lambda act: not any(
                    bad in json.dumps(act.get("parameters", {})).lower()
                    for bad in ["rm -rf", "drop table", "drop database", "format c:"]
                ),
                severity="hard",
            )
        )
        ctx.contract_engine.register_contract(safety_contract)

        return ctx

    def _persist(self, ctx: SessionContext) -> None:
        cfg = ctx.config
        self.state_store.save(ctx.state_tree, ctx.session_id, session_metadata={
            "tenant_id": ctx.tenant_id,
            "objective": ctx.objective,
            "created_at": ctx.created_at.isoformat(),
            "total_actions": ctx.total_actions,
            "total_tokens": ctx.total_tokens,
            "status": ctx.status,
            "completion_verified": ctx.completion_verified,
            "peak_drift": ctx.peak_drift,
            "max_drift_score": cfg.contract_policy.max_drift_score,
            "episodic_decay_rate": cfg.memory_policy.episodic_decay_rate,
            "enable_auto_checkpoint": cfg.recovery_policy.enable_auto_checkpoint,
        })

    async def create_session(
        self,
        objective: str,
        tenant_id: str = "default_tenant",
        max_drift_score: float = 0.27,
        episodic_decay_rate: float = 0.15,
        enable_auto_checkpoint: bool = True,
        initial_state: Optional[dict[str, Any]] = None,
    ) -> SessionContext:
        """Create and initialize a new persistent session."""
        session_id = str(SessionId())
        ctx = self._context(
            session_id, tenant_id, objective, max_drift_score,
            episodic_decay_rate, enable_auto_checkpoint,
        )
        ctx.state_tree.root.subtask.objective = objective
        if initial_state:
            ctx.state_tree.root.state_data = dict(initial_state)
        self._persist(ctx)

        async with self._lock:
            self._active_sessions[session_id] = ctx

        await ctx.emit_event(
            event_type="session_started",
            actor="system",
            payload={"objective": objective, "tenant_id": tenant_id},
        )

        logger.info("Created session %s for tenant %s", session_id, tenant_id)
        return ctx

    async def get_session(self, session_id: str) -> Optional[SessionContext]:
        """Retrieve an active session or lazily restore from durable storage."""
        async with self._lock:
            if session_id in self._active_sessions:
                ctx = self._active_sessions[session_id]
                ctx.last_accessed = datetime.now(timezone.utc)
                return ctx

            try:
                tree, info = self.state_store.load_session(session_id)
            except FileNotFoundError:
                return None
            ctx = self._context(
                session_id, info.get("tenant_id", self.config.default_tenant_id),
                info.get("objective", tree.root.subtask.objective),
                info.get("max_drift_score", 0.27), info.get("episodic_decay_rate", 0.15),
                info.get("enable_auto_checkpoint", True),
            )
            ctx.state_tree = tree
            ctx.created_at = (datetime.fromisoformat(info["created_at"])
                              if "created_at" in info else tree.root.created_at)
            if info:
                ctx.total_actions = info["total_actions"]
                ctx.total_tokens = info["total_tokens"]
                ctx.status = info["status"]
                ctx.completion_verified = info["completion_verified"]
                ctx.peak_drift = info["peak_drift"]
            else:
                # The previous format did not store tenant or request parameters.
                for node in tree.nodes.values():
                    ctx.total_actions += len(node.action_trace)
                    ctx.total_tokens += sum(
                        row.get("result", {}).get("tokens_used", 0) for row in node.action_trace
                    )
                if tree.get_active_node().phase == StatePhase.VERIFIED:
                    ctx.status = "completed"
                    ctx.completion_verified = True
            self._active_sessions[session_id] = ctx
            logger.info("Restored session %s from persistent store", session_id)
            return ctx

    async def list_sessions(self) -> list[str]:
        """List all active and durable session IDs."""
        durable = self.state_store.list_sessions()
        async with self._lock:
            active = list(self._active_sessions.keys())
        return sorted(list(set(durable + active)))

    async def evaluate_action(
        self, session_id: str, proposal: ActionProposal
    ) -> tuple[ActionVerdict, list[str], float]:
        """Evaluate action proposal against behavioral contracts."""
        ctx = await self.get_session(session_id)
        if not ctx:
            raise KeyError(f"Session {session_id} not found")

        async with ctx.lock:
            current_state = ctx.state_tree.get_active_node().state_data
            verdict, reasons = ctx.contract_engine.evaluate_proposal(proposal, current_state)
            drift_status = ctx.contract_engine.get_drift_status()
            current_drift = drift_status.get("current_drift", 0.0)

            if current_drift > ctx.peak_drift:
                ctx.peak_drift = current_drift

            await ctx.emit_event(
                event_type="action_evaluated",
                actor="governor",
                payload={
                    "action_id": proposal.action_id,
                    "tool": proposal.tool_name,
                    "verdict": verdict.name,
                    "reasons": reasons,
                    "current_drift": current_drift,
                },
                severity="info" if verdict == ActionVerdict.APPROVE else "warning",
            )

            return verdict, reasons, current_drift

    async def commit_action_result(
        self,
        session_id: str,
        proposal: ActionProposal,
        result: ActionResult,
    ) -> dict[str, Any]:
        """Commit an approved action execution result to canonical state."""
        ctx = await self.get_session(session_id)
        if not ctx:
            raise KeyError(f"Session {session_id} not found")

        async with ctx.lock:
            active_node = ctx.state_tree.get_active_node()
            active_node.add_action(proposal.to_dict(), result.to_dict())

            ctx.total_actions += 1
            ctx.total_tokens += result.tokens_used

            # Update state with state_diff
            if result.state_diff:
                active_node.state_data.update(result.state_diff)

            # Govern memory writes
            if result.success and result.output:
                entry = MemoryEntry(
                    tier=MemoryTier.EPISODIC,
                    content=f"Tool '{proposal.tool_name}': {result.output[:300]}",
                    source_action_id=proposal.action_id,
                    source_node_id=str(active_node.node_id),
                )
                v, _ = ctx.memory_governor.write(entry)

            # Persist state update
            self._persist(ctx)

            await ctx.emit_event(
                event_type="action_executed" if result.success else "action_failed",
                actor="executor",
                payload={
                    "action_id": proposal.action_id,
                    "success": result.success,
                    "total_actions": ctx.total_actions,
                    "tokens_used": result.tokens_used,
                },
            )

            return {
                "active_node_id": str(active_node.node_id),
                "total_actions": ctx.total_actions,
                "canonical_state": active_node.state_data,
            }

    async def verify_completion_claim(
        self,
        session_id: str,
        claim: CompletionClaim,
    ) -> tuple[CompletionVerdict, float, int, int, bool]:
        """Evaluate completion claim against anti-fabrication firewall."""
        ctx = await self.get_session(session_id)
        if not ctx:
            raise KeyError(f"Session {session_id} not found")

        async with ctx.lock:
            current_state = ctx.state_tree.get_active_node().state_data
            verification = ctx.firewall.verify_claim(claim, current_state)
            allowed = ctx.firewall.is_completion_allowed(verification)

            if allowed:
                ctx.completion_verified = True
                ctx.status = "completed"
                # Mark tree node verified
                ctx.state_tree.get_active_node().mark_verified()
                self._persist(ctx)

            await ctx.emit_event(
                event_type="completion_verified" if allowed else "completion_rejected",
                actor="firewall",
                payload={
                    "verdict": verification.verdict.name,
                    "confidence": verification.confidence,
                    "passed": verification.passed_count,
                    "failed": verification.failed_count,
                    "allowed": allowed,
                },
                severity="info" if allowed else "error",
            )

            return (
                verification.verdict,
                verification.confidence,
                verification.passed_count,
                verification.failed_count,
                allowed,
            )
