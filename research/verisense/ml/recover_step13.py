#!/usr/bin/env python3
"""VeriSense AI 13 · Local recovery of flagged sensor outputs from a completed Step 12 run.

Put this file inside VeriSense-Recovery/ml/. Run, for example,
    python -u ml/recover_step13.py --run12 step12-w9xgzwfs
No model, credentials, API calls, downloads or test split are required.
The original run is read-only. SQLite checkpoints make a retry resumable.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import closing
import csv
from dataclasses import dataclass
import datetime as dt
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import tempfile

ML = Path(__file__).resolve().parent
ROOT = ML.parent
sys.path[:0] = [str(ML), str(ROOT), str(ROOT / "src")]
if not (ML / "build_features.py").is_file():
    raise SystemExit("Save recover_step13.py in VeriSense-Recovery/ml/ beside build_features.py.")
import build_features as generator
from benchmarks.workflows import StreamTool
from lab.sensor_csv import SensorCase
from my_first_check import sensor_ok

POLICY = "ML adaptive"
INPUTS = ("summary.json", "calls.jsonl", "review/review_plan.csv", "review/decisions.csv")
SOURCES = ("ml/build_features.py", "benchmarks/workflows.py", "my_first_check.py")
RESULTS = ("corrected.csv", "repair_log.csv", "remaining_errors.csv", "by_workflow.csv")
COLUMNS = ("workflow", "tick", "window", "run", "before", "after", "review", "status")
LOG = ("workflow", "tick", "old_code", "new_code", "source_temp", "source_rh")
AUDIT = ("workflow", "tick", "seen_temp", "seen_rh", "cache_age", "source_temp",
         "source_rh", "expected", "after", "review")


def check(ok, why):
    if not ok:
        raise ValueError(why)


def digest(content):
    return hashlib.sha256(content).hexdigest()


def csv_rows(content):
    return list(csv.DictReader(io.StringIO(content.decode("utf-8-sig"), newline="")))


def write_csv(file, columns, rows):
    with file.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)
        f.flush()
        os.fsync(f.fileno())


@dataclass(frozen=True)
class Row:
    workflow: str
    tick: int
    window: int
    run: int
    temp: int
    rh: int
    age: int
    before: int
    decision: str


def read_inputs(path):
    """Join only the saved plan, observed decisions, call receipts and configuration."""
    files = {n: (path/n).read_bytes() for n in INPUTS}
    info = json.loads(files["summary.json"])
    hashes = {n: digest(data) for n, data in files.items()}
    check(info["review_plan_sha256"] == hashes["review/review_plan.csv"], "Review plan changed.")
    check(info["active_policy"] == POLICY and info["generator_seed"] == generator.SEED,
          "Incompatible Step 12 policy or source generator.")
    check((info["windows"], info["runs_per_window"], info["events_per_run"],
           info["mean_checks"], info["min_checks"], info["max_checks"]) == (10, 6, 50, 10, 5, 15),
          "This script expects the Step 12 sensor design.")
    for n in SOURCES:
        check(info["sources"][n] == digest((ROOT/n).read_bytes()), f"Project file changed since Step 12: {n}")
    plan = csv_rows(files["review/review_plan.csv"])
    decisions = csv_rows(files["review/decisions.csv"])
    check(len(plan) == len(decisions) == 3000, "Expected 3,000 matched records.")
    calls = [json.loads(line) for line in files["calls.jsonl"].splitlines() if line.strip()]
    accepted = [r for r in calls if r["accepted"] is True]
    check([r["tool"] for r in accepted] == ["read_batch", "calculate_alerts", "stage_report"],
          "Step 12 tool trace is incomplete.")
    groups = defaultdict(list)
    windows = Counter()
    counts = Counter()
    for i, (p, d) in enumerate(zip(plan, decisions, strict=True)):
        w, k = divmod(i, 300)
        j, tick = divmod(k, 50)
        group = f"s12-sensor-{int(info['namespace_seed'])}-{w:02d}-{j:02d}"
        check(all(p[key] == d[key] for key in ("workflow", "tick", "window", "run", "candidate")),
              f"Decision and plan disagree at row {i}.")
        check((p["workflow"], int(p["tick"]), int(p["window"]), int(p["run"])) == (group, tick, w, j),
              f"Unknown, duplicated or out-of-order record at row {i}.")
        selected, decision = p[POLICY], d["decision"]
        check(selected == d["selected"] and
              ((selected == "0" and decision == "UNCHECKED") or
               (selected == "1" and decision in ("VERIFIED", "FLAGGED"))),
              f"Invalid decision at row {i}.")
        item = Row(group, tick, w, j, int(p["seen_temp"]), int(p["seen_rh"]),
                   int(p["cache_age"]), int(p["candidate"]), decision)
        check(sensor_ok(item.temp, item.rh, item.before), f"Cached sensor calculation mismatch at row {i}.")
        groups[group].append(item)
        counts[decision.lower()] += 1
        windows[w] += int(selected)
    check(len(groups) == 60 and all(5 <= sum(x.decision != "UNCHECKED" for x in seq) <= 15
                                    for seq in groups.values()), "Inconsistent per-run budget.")
    check(len(windows) == 10 and set(windows.values()) == {60}, "Inconsistent window budget.")
    logged = accepted[-1]["result"]
    check(all(logged[k] == counts[k] for k in ("flagged", "verified", "unchecked")),
          "The decision counts do not match the Step 12 call log.")
    return dict(groups), hashes


def historical_inputs(rows, flagged_ticks):
    """Expose only flagged ticks. Count all generator work needed to reproduce them."""
    wanted = set(flagged_ticks)
    check(wanted == {r.tick for r in rows if r.decision == "FLAGGED"},
          "Source access must match the exact flag set.")
    if not wanted:
        return {}, 0
    trace = generator.stream("sensor", rows[0].workflow)
    last = max(wanted)
    retrieved = {}
    for tick in range(last + 1):
        pair = next(trace)
        if tick in wanted:
            retrieved[tick] = pair
    return retrieved, last + 1


def recalculate(rows, readings):
    # The existing deterministic sensor tool sees the saved cache plus only the
    # authorized source substitutions. Call its calculator just for flagged ticks.
    if not readings:
        return {}
    pairs = tuple(readings.get(r.tick, (r.temp, r.rh)) for r in rows)
    case = SensorCase("sensor", len(rows), 0, "clean", pairs)
    with tempfile.TemporaryDirectory(prefix="verisense13-tool-") as scratch:
        tool = StreamTool(case, "select", Path(scratch), rows[0].workflow)
        return {tick: tool.produce(tick) for tick in readings}


def repair_group(rows):
    targets = [r.tick for r in rows if r.decision == "FLAGGED"]
    readings, steps = historical_inputs(rows, targets)
    proposal = recalculate(rows, readings)
    check(set(proposal) == set(targets), "Tool returned unexpected repair targets.")
    repairs = []
    for tick in targets:
        r, (t, h), new = rows[tick], readings[tick], proposal[tick]
        check(not sensor_ok(t, h, r.before), f"Flag contradicts historical reading: {r.workflow}/{tick}")
        check(new != r.before and sensor_ok(t, h, new), "Recalculation failed independent verification.")
        repairs.append((r.workflow, tick, r.before, new, t, h))
    return repairs, steps


def open_journal(path, identity):
    db = sqlite3.connect(path)
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("PRAGMA foreign_keys=ON")
        db.executescript("""
        CREATE TABLE IF NOT EXISTS source(id INTEGER PRIMARY KEY CHECK(id=1), fingerprint TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS checkpoints(workflow TEXT PRIMARY KEY, prefix_ticks INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS repairs(
            workflow TEXT REFERENCES checkpoints(workflow), tick INTEGER, old_code INTEGER, new_code INTEGER,
            source_temp INTEGER, source_rh INTEGER, PRIMARY KEY(workflow,tick),
            CHECK(old_code BETWEEN 0 AND 3 AND new_code BETWEEN 0 AND 3 AND old_code!=new_code));
        """)
        with db:
            db.execute("INSERT OR IGNORE INTO source VALUES(1,?)", (identity,))
        check(db.execute("SELECT fingerprint FROM source WHERE id=1").fetchone() == (identity,),
              "Inputs or recovery code have changed. Prior journal preserved.")
        return db
    except BaseException:
        db.close()
        raise


def recover(db, groups):
    """Checkpoint one complete workflow per SQL transaction, including empty ones."""
    previous = {r[0] for r in db.execute("SELECT workflow FROM checkpoints")}
    check(previous <= set(groups), "Journal contains an unknown workflow.")
    for group, rows in groups.items():
        if group in previous:
            continue
        repairs, steps = repair_group(rows)
        with db:
            db.execute("INSERT INTO checkpoints VALUES(?,?)", (group, steps))
            db.executemany("INSERT INTO repairs VALUES(?,?,?,?,?,?)", repairs)
    return len(previous)


def freeze(db, groups, folder):
    """Materialize the corrected copy and the patch log before opening the grader."""
    patches = db.execute("SELECT * FROM repairs ORDER BY workflow,tick").fetchall()
    index = {(p[0], p[1]):p for p in patches}
    rows = []
    target_count = 0
    for group, batch in groups.items():
        for r in batch:
            patch = index.get((group, r.tick))
            check((patch is not None) == (r.decision == "FLAGGED"), "Journal has a missing or extra target.")
            after, status = r.before, r.decision
            if patch is not None:
                _, _, before, after, t, h = patch
                check(before == r.before and not sensor_ok(t,h,before) and sensor_ok(t,h,after),
                      "Invalid recorded repair.")
                target_count += 1
                status = "REPAIRED"
            rows.append((group, r.tick, r.window, r.run, r.before, after, r.decision, status))
    check(target_count == len(patches), "Unmatched repair record.")
    write_csv(folder/"corrected.csv", COLUMNS, rows)
    write_csv(folder/"repair_log.csv", LOG, patches)
    return digest((folder/"corrected.csv").read_bytes()), len(patches)


def grade(groups, folder, frozen_hash):
    """Post-repair audit only. Regenerate all original source ticks independently."""
    frozen = (folder/"corrected.csv").read_bytes()
    check(digest(frozen) == frozen_hash, "Corrected copy changed before grading.")
    saved = iter(csv_rows(frozen))
    misses, overview = [], []
    metrics = Counter(before_errors=0, after_errors=0, fixed=0, new_errors=0, changed=0, rows=0)
    for group, batch in groups.items():
        before_bad = after_bad = n_changed = 0
        # No source label table, including the Step 12 grading CSV, is opened.
        for r, (t, h) in zip(batch, generator.stream("sensor", group), strict=True):
            d = next(saved)
            check((d["workflow"], int(d["tick"]), int(d["before"]), d["review"]) ==
                  (group, r.tick, r.before, r.decision), "Saved record is out of sync.")
            new = int(d["after"])
            expected = int(t > 35) + 2*int(h >= 80)
            old_bad, new_bad = r.before != expected, new != expected
            changed = new != r.before
            check(changed == (r.decision == "FLAGGED"), "Unexpected change set.")
            if r.decision != "UNCHECKED":
                check(old_bad == (r.decision == "FLAGGED"), "Selected row contradicts historical data.")
            if new_bad:
                misses.append((group, r.tick, r.temp, r.rh, r.age, t, h, expected, new, r.decision))
            metrics.update(rows=1, before_errors=int(old_bad), after_errors=int(new_bad), changed=int(changed),
                           fixed=int(old_bad and not new_bad), new_errors=int(not old_bad and new_bad))
            before_bad += old_bad
            after_bad += new_bad
            n_changed += changed
        overview.append((group, before_bad, n_changed, after_bad))
    check(next(saved, None) is None and metrics["rows"] == 3000, "Bad output row count.")
    check(metrics["new_errors"] == 0 and metrics["changed"] == metrics["fixed"], "Regression found.")
    check(all(m[-1] == "UNCHECKED" for m in misses), "A flagged output is still incorrect.")
    check(digest((folder/"corrected.csv").read_bytes()) == frozen_hash, "Audit changed the corrected copy.")
    write_csv(folder/"remaining_errors.csv", AUDIT, misses)
    write_csv(folder/"by_workflow.csv", ("workflow", "errors_before", "repairs", "errors_after"), overview)
    return dict(metrics, workflows_changed=sum(r[2] > 0 for r in overview),
                workflows_with_remaining_errors=sum(r[3] > 0 for r in overview))


def sync_folder(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def completed(folder, identity):
    record = json.loads((folder/"summary.json").read_bytes())
    check(record["input_identity"] == identity, "This folder belongs to different inputs. Results preserved.")
    for n in RESULTS:
        check(digest((folder/n).read_bytes()) == record["output_sha256"][n],
              f"Existing {n} has changed. No files were overwritten.")
    return record


def process(path, dest):
    groups, hashes = read_inputs(path)
    proof = {"files":hashes, "step13":digest(Path(__file__).read_bytes()), "run":path.name}
    identity = digest(json.dumps(proof, sort_keys=True).encode("utf-8"))
    check(not dest.is_symlink(), "Use a local results directory.")
    dest.mkdir(exist_ok=True, mode=0o700)
    final = dest/"results"
    with (dest/".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if final.exists():
            return completed(final, identity), "Already complete. Verified saved files. No new lookups or writes."
        with closing(open_journal(dest/"recovery.sqlite3", identity)) as db:
            resumed = recover(db, groups)
            print(f"Committed workflows: {len(groups)} | recovered from journal: {resumed}")
            prefix = db.execute("SELECT SUM(prefix_ticks) FROM checkpoints").fetchone()[0]
            with tempfile.TemporaryDirectory(prefix=".pending-", dir=dest) as tmp:
                pending = Path(tmp)
                folder = pending/"results"
                folder.mkdir()
                frozen, total = freeze(db, groups, folder)
                print(f"Frozen corrected copy | {total} flagged source lookups | starting offline audit")
                metrics = grade(groups, folder, frozen)
                check(total == metrics["fixed"], "Repair counts disagree.")
                n = Counter(r.decision for batch in groups.values() for r in batch)
                check(all(digest((path/key).read_bytes()) == h for key, h in hashes.items()),
                      "Step 12 changed during recovery. Results were not published.")
                record = {
                    "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
                    "input_identity": identity, "inputs": proof, "decisions": dict(n), "metrics": metrics,
                    "step12_checks": n["FLAGGED"] + n["VERIFIED"],
                    "unique_repair_lookups": total, "reconstructed_prefix_ticks": prefix,
                    "offline_audit_ticks": metrics["rows"], "resumed_workflows": resumed,
                    "output_sha256": {name:digest((folder/name).read_bytes()) for name in RESULTS},
                    "scope": [
                        "New local copy of synthetic data. The original Step 12 run is read-only.",
                        "Only flagged events receive a historical source lookup and tool recomputation.",
                        "To reach a flagged tick, the seeded simulator traverses the preceding ticks.",
                        "Counts cover the committed work. Interrupted transactions may require extra replay.",
                        "Full-source offline grading occurs after freezing the corrected copy.",
                        "No additional LLM inference, model training, test split or external alerts."
                    ]
                }
                with (folder/"summary.json").open("x", encoding="utf-8") as f:
                    json.dump(record, f, indent=2, allow_nan=False)
                    f.write("\n")
                    f.flush()
                    os.fsync(f.fileno())
                sync_folder(folder)
                check(not final.exists(), "Results already exist. No overwrite.")
                folder.rename(final)
                sync_folder(dest)
        return completed(final, identity), "Recovery complete. Original Step 12 files preserved."


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run12", required=True, help="Step 12 folder name, without the runs/ prefix")
    args = parser.parse_args()
    check(re.fullmatch(r"step12-[a-zA-Z0-9_-]+", args.run12), "Provide a Step 12 run name only.")
    path = ROOT/"runs"/args.run12
    check(path.is_dir() and not path.is_symlink(), f"Missing Step 12 run: {path}")
    dest = path.with_name("step13-" + path.name.removeprefix("step12-"))
    print("Step 13 | historical sensor recovery | no Ollama or network needed")
    print("Input:", path.relative_to(ROOT))
    record, message = process(path, dest)
    m = record["metrics"]
    print(message)
    print(f"Errors before: {m['before_errors']} | fixed: {m['fixed']} | new: {m['new_errors']} "
          f"| remaining: {m['after_errors']}")
    print(f"Changed {m['changed']} of {m['rows']} rows in {m['workflows_changed']} workflows.")
    print(f"Untouched: {record['decisions'].get('VERIFIED',0)} verified and "
          f"{record['decisions'].get('UNCHECKED',0)} unchecked.")
    print(f"Original checks: {record['step12_checks']} | separate logical repair lookups: "
          f"{record['unique_repair_lookups']} | simulator prefix ticks: {record['reconstructed_prefix_ticks']}")
    print(f"Separate offline grading: {record['offline_audit_ticks']} ticks. Step 7 test set untouched.")
    print("Saved:", (dest/"results").relative_to(ROOT))
    print("VERISENSE_STEP13_OK")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Interrupted. Repeat the same command to resume.")
    except BlockingIOError:
        sys.exit("STEP13_ERROR: another recovery may still be running. Let it finish.")
    except (OSError, ValueError, KeyError, TypeError, StopIteration, sqlite3.Error, csv.Error) as exc:
        sys.exit(f"STEP13_ERROR: {exc}")

