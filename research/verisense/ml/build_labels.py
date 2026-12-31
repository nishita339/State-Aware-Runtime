"""VeriSense AI lab, Step 5. Label saved sensor events before and after full replay.

Run from VeriSense-Recovery with: python ml/build_labels.py
Only Python's standard library is used. This is an audit table, not a training set.
"""
import csv
import json
from pathlib import Path

CONDITIONS = ("clean", "tool", "persistent")


def load_runs(folder):
    """Pick the newest synthetic demo per condition, ignoring personal CSV runs."""
    paths = sorted(folder.glob("sensor-*/trace.json"),
                   key=lambda p: (p.stat().st_mtime_ns, p.name), reverse=True)
    chosen = {}
    for path in paths:
        trace = json.loads(path.read_text(encoding="utf-8"))
        condition = trace.get("fault")
        if trace.get("source") == "synthetic" and condition in CONDITIONS:
            chosen.setdefault(condition, (path.parent.name, trace))
        if len(chosen) == len(CONDITIONS):
            break
    for condition in CONDITIONS:
        if condition not in chosen:
            raise SystemExit(f"Missing run. Try: python first_run.py --fault {condition}")
    return chosen


def build_rows(chosen):
    """One row per input event. Compare the same input across the three conditions."""
    reference = chosen["clean"][1]
    rows = []
    for condition in CONDITIONS:
        run_id, trace = chosen[condition]
        if any(trace[k] != reference[k] for k in ("input", "expected", "cut")):
            raise ValueError("The three runs must share inputs, targets and checkpoint.")
        full = trace["runs"]["full"]
        events = zip(trace["input"], full["produced"], full["final"],
                     trace["expected"], strict=True)
        for event, ((temp, humidity), emitted, final, expected) in enumerate(events):
            # 1 = incorrect, 0 = correct. The fault name is never used as the label.
            initial_error = int(emitted != expected)
            remaining_error = int(final != expected)
            rows.append(dict(run_id=run_id, condition=condition, event=event,
                             temperature=temp, humidity=humidity, emitted=emitted,
                             expected=expected, final=final,
                             initial_error=initial_error, remaining_error=remaining_error))
        if full["valid"] != (full["final"] == trace["expected"]):
            raise ValueError(f"Final labels disagree with the recorded grader in {run_id}")
    if not rows:
        raise ValueError("No events to label.")
    return rows


def main():
    root = Path.cwd()
    if not (root / "first_run.py").is_file():
        raise SystemExit("First run: cd ~/verisense-study/VeriSense-Recovery")
    rows = build_rows(load_runs(root / "runs"))
    output = root / "ml" / "pilot_labels.csv"
    output.parent.mkdir(exist_ok=True)
    # Preserve an existing table if it differs from this run.
    columns = list(rows[0])
    if output.exists():
        with output.open(encoding="utf-8", newline="") as f:
            previous = list(csv.reader(f))
        if previous != [columns] + [[str(r[k]) for k in columns] for r in rows]:
            raise SystemExit("Existing ml/pilot_labels.csv differs. Rename it before rerunning.")
    else:
        with output.open("x", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            writer.writerows(rows)

    print("Full replay | Event 2 | 1 means incorrect")
    print("Condition     Emitted  Expected  Final  Initial error  Remaining error")
    for r in rows:
        if r["event"] == 2:
            print(f"{r['condition']:<13} {r['emitted']:>7} {r['expected']:>9}"
                  f" {r['final']:>6} {r['initial_error']:>14} {r['remaining_error']:>16}")
    print("Rows:", len(rows))
    print("Initial errors:", sum(r["initial_error"] for r in rows))
    print("Remaining errors:", sum(r["remaining_error"] for r in rows))
    print("Saved:", output.relative_to(root))
    print("VERISENSE_STEP5_OK")


if __name__ == "__main__":
    main()
