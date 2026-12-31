"""Recovery for deterministic, replayable integer streams in a private flat directory.

The directory must be owned by one writer. One row is [event_index, value].
The protocol commits to what the tool reported, not the meaning of the value.
"""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path
from random import Random
from tempfile import NamedTemporaryFile
from typing import Callable

from .config import RecoveryPolicy
from .recovery import CheckpointManager, RollbackEngine
from .state_store import StateTree


def encode(index: int, value: int) -> bytes:
    if type(index) is not int or type(value) is not int:
        raise ValueError("only two integer fields are supported")
    return f"[{index},{value}]\n".encode("ascii")


def link(previous: str, row: bytes) -> str:
    return hashlib.sha256(bytes.fromhex(previous) + row).hexdigest()


def replace_one(path: Path, payload: bytes) -> None:
    """One atomic replacement. Grouped replacements are not a transaction."""
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        staged = Path(f.name)
        try:
            f.write(payload)
            f.flush()
        except BaseException:
            f.close()
            staged.unlink(missing_ok=True)
            raise
    try:
        os.replace(staged, path)
    finally:
        staged.unlink(missing_ok=True)


@dataclass
class Receipt:
    count: int = 0
    digest: str = "00" * 32

    def add(self, row: bytes) -> None:
        self.count += 1
        self.digest = link(self.digest, row)


def read_receipt(path: Path) -> Receipt | None:
    """Compare canonical JSON values, tolerating changes in whitespace."""
    if path.is_symlink() or not path.is_file():
        return None
    result = Receipt()
    try:
        with path.open("rb") as f:
            for line in f:
                row = json.loads(line.decode("utf-8"))
                if type(row) is not list or len(row) != 2:
                    return None
                result.add(encode(*row))
        return result
    except (OSError, ValueError, RecursionError):
        return None


class PartitionLog:
    """A single trusted producer and an isolated directory, no external effects."""
    def __init__(self, out: Path, checkpoint_dir: Path, partitions: int = 4):
        if partitions < 1:
            raise ValueError("need at least one partition")
        self.out, self.directory = out, checkpoint_dir
        out.mkdir(parents=True, exist_ok=True)
        if out.is_symlink() or any(out.iterdir()):
            raise ValueError("use a fresh private output directory")
        if checkpoint_dir.resolve().is_relative_to(out.resolve()):
            raise ValueError("checkpoints must live outside the output directory")
        checkpoint_dir.mkdir(parents=True, exist_ok=False)
        self.names = tuple(f"part-{i}.jsonl" for i in range(partitions))
        self.receipts = {n: Receipt() for n in self.names}
        self.cursor = 0
        for n in self.names:
            (out / n).touch(exist_ok=False)
        self.saved_bytes = self.written_bytes = self.replayed = 0
        self.probes = self.probe_hits = 0
        self.repaired_files = 0
        self.checkpoint_id = ""

    def name(self, i: int) -> str:
        return self.names[i % len(self.names)]

    def append(self, i: int, value: int) -> None:
        if i != self.cursor:
            raise ValueError("the producer must append in input order")
        name = self.name(i)
        path = self.out / name
        if path.is_symlink():
            raise ValueError("linked output")
        row = encode(i, value)
        with path.open("ab") as f:
            f.write(row)
        self.receipts[name].add(row)
        self.cursor += 1

    def agrees(self) -> bool:
        return (set(p.name for p in self.out.iterdir()) == set(self.names)
                and all(read_receipt(self.out / n) == self.receipts[n] for n in self.names))

    def save(self, session: str, keep_bytes: bool) -> None:
        if self.checkpoint_id:
            raise RuntimeError("one cut per instance")
        state = {"cursor": self.cursor,
                 "receipts": {n: asdict(r) for n, r in self.receipts.items()}}
        tree = StateTree(state)
        saved = CheckpointManager(RecoveryPolicy(), self.directory).create_checkpoint(
            session, str(tree.active_node_id), tree.to_checkpoint(), {}, self.out, {})
        if set(saved.workspace_snapshot) != set(self.names):
            raise ValueError("incomplete manifest")
        if keep_bytes:
            copies = self.directory / "copies"
            copies.mkdir()
            for n in self.names:
                b = (self.out / n).read_bytes()
                if hashlib.sha256(b).hexdigest() != saved.workspace_snapshot[n]:
                    raise ValueError("output changed during capture")
                replace_one(copies / n, b)
                self.saved_bytes += len(b)
        self.checkpoint_id = str(saved.checkpoint_id)

    def recover(self, method: str, produce: Callable[[int], int]) -> bool:
        """Reload logical state from disk, optionally reconcile files, return boundary status.

        Replay is permitted only for an indexed, deterministic and side-effect-free producer.
        'rebuild' intentionally replaces old receipts with a fresh run of the whole prefix.
        """
        if method not in {"logical", "guard", "full", "delta", "select", "rebuild"}:
            raise ValueError("unknown recovery method")
        manager = CheckpointManager(RecoveryPolicy(), self.directory)
        data = RollbackEngine(manager).rollback_to(self.checkpoint_id)
        state = StateTree.from_checkpoint(data["state_tree_snapshot"]).get_active_node().state_data
        self.cursor = state["cursor"]
        self.receipts = {n: Receipt(**state["receipts"][n]) for n in self.names}
        expected = data["workspace_snapshot"]
        if set(expected) != set(self.names):
            raise ValueError("bad checkpoint manifest")
        if method == "logical":
            return True
        if any(p.is_symlink() or p.name not in self.names or not p.is_file()
               for p in self.out.iterdir()):
            raise ValueError("unexpected directory entry")
        if method in {"guard", "full", "delta"}:
            changed = []
            for n in self.names:
                path = self.out / n
                if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != expected[n]:
                    changed.append(n)
            if method == "guard":
                return not changed
            for n in self.names if method == "full" else changed:
                b = (self.directory / "copies" / n).read_bytes()
                if hashlib.sha256(b).hexdigest() != expected[n]:
                    raise ValueError("checkpoint copy is unavailable or inconsistent")
                self._replace(n, b)
            return True

        for bucket, n in enumerate(self.names):
            if method == "select" and read_receipt(self.out / n) == self.receipts[n]:
                continue
            new, b = Receipt(), bytearray()
            for i in range(bucket, self.cursor, len(self.names)):
                row = encode(i, produce(i))
                self.replayed += 1
                new.add(row)
                b.extend(row)
            if method == "select" and new != self.receipts[n]:
                return False
            self._replace(n, bytes(b))
            self.receipts[n] = new
        return True

    def sample_and_repair(self, produce: Callable[[int], int], per_part: int, rng: Random) -> None:
        """After selective restore, recompute uniformly sampled entries in each partition.

        The replay source must be immutable. A mismatch authorizes a fresh receipt for
        that partition, using an entirely new computation with the sampled values reused.
        This handles a transient tool error but will reproduce a deterministic bug.
        """
        if per_part < 1 or not self.checkpoint_id or not self.agrees():
            raise ValueError("probe requires a consistent restored prefix and a positive budget")
        for bucket, name in enumerate(self.names):
            indices = range(bucket, self.cursor, len(self.names))
            sampled = rng.sample(indices, min(per_part, len(indices)))
            fresh = {i: produce(i) for i in sampled}
            self.probes += len(sampled)
            observed = {}
            with (self.out / name).open("rb") as f:
                for line in f:
                    key, val = json.loads(line)
                    if key in fresh:
                        observed[key] = val
            if fresh == observed:
                continue
            self.probe_hits += 1
            new, payload = Receipt(), bytearray()
            for i in indices:
                if i in fresh:
                    value = fresh[i]
                else:
                    value = produce(i)
                    self.replayed += 1
                row = encode(i, value)
                new.add(row)
                payload.extend(row)
            self._replace(name, bytes(payload))
            self.receipts[name] = new

    def _replace(self, n: str, b: bytes) -> None:
        replace_one(self.out / n, b)
        self.written_bytes += len(b)
        self.repaired_files += 1
