"""Offline VeriSense AI recovery experiment. The fake ticket service uses only a local database."""
from pathlib import Path
from tempfile import mkdtemp
import argparse
import json
from recovery_lab.study import POLICIES, ROOT, SCENARIOS, run_case, study


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--scenario", choices=list(SCENARIOS), default="crash_after")
    mode.add_argument("--study", action="store_true", help="Run the complete comparison")
    parser.add_argument("--workers", type=int, choices=(1,2,3,4), default=2)
    args = parser.parse_args()
    (ROOT/"runs").mkdir(exist_ok=True)
    out = Path(mkdtemp(dir=ROOT/"runs", prefix="recovery-"))
    print("Working folder:", out.relative_to(ROOT))
    if args.study:
        totals = study(out, args.workers)
        print(f"{'Policy':<11} {'Runs':>6} {'Verified':>10} {'False done':>12} {'Duplicate runs':>16} {'Unresolved':>12} {'Conflict':>10}")
        for r in totals:
            print(f"{r['policy']:<11} {r['runs']:6} {r['verified']:10} {r['false_success']:12} {r['duplicate_run']:16} {r['unresolved']:12} {r['conflict']:10}")
        names = ("trials.csv", "summary.csv", "by_scenario.csv")
        match = all((out/f).read_bytes() == (ROOT/"recovery_results"/f).read_bytes() for f in names)
        print("All three tables match the bundled data." if match else "Tables differ. Inspect before reporting.")
        if not match:
            raise SystemExit(1)
    else:
        print("Scenario:", args.scenario, "| local simulation, zero real tickets")
        print(f"{'Policy':<11} {'Writes':>7} {'Reads':>6} {'Tickets':>8}   {'Decision':<12} Grader")
        for p in POLICIES:
            row, trace = run_case(out/p, p, args.scenario)
            (out/p/"trace.json").write_text(json.dumps(trace,indent=2), encoding="utf8")
            result = "verified" if row["verified"] else "FALSE SUCCESS" if row["false_success"] else "incomplete"
            print(f"{p:<11} {row['writes']:7} {row['reads']:6} {row['tickets']:8}   {row['decision']:<12} {result}")
        print("Open the trace.json inside each method folder to inspect the evidence.")
        print("Next: python recovery_demo.py --scenario revised_after")


if __name__ == "__main__":
    main()
