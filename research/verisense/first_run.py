"""Watch one real run of the local runtime on synthetic or local sensor inputs."""
from pathlib import Path
import argparse
import csv
import json
import sys
from tempfile import mkdtemp

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME / "src"))
from benchmarks.run_experiment import quiet
from lab.run import Case, compare
from lab.sensor_csv import load_csv


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fault", choices=["persistent", "tool", "clean"],
                        help="Default is persistent for the demo, clean for CSV files.")
    parser.add_argument("--csv", type=Path, help="Read 6-100 temperature and humidity pairs")
    args = parser.parse_args()
    fault = args.fault or ("clean" if args.csv else "persistent")
    try:
        case = load_csv(args.csv, fault) if args.csv else Case("sensor", 10, 0, fault)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    if args.csv:
        print("CSV input. The rule checks computed alerts, not sensor calibration.")
        print("Only the two readings are copied to the trace. The synthetic tree is off.")
    if fault != "clean":
        print("Test condition: an error is deliberately injected into the computed alert.")
    quiet()
    (HOME / "runs").mkdir(exist_ok=True)
    folder = Path(mkdtemp(prefix="sensor-", dir=HOME / "runs"))
    trace = compare(case, root=folder, use_tree=not args.csv)
    trace_path = folder / "trace.json"
    trace_path.write_text(json.dumps({"source": "csv" if args.csv else "synthetic", "fault": fault, **trace}, indent=2), encoding="utf8")

    i = (case.seed * 3 + case.steps) % 4  # target in StreamTool
    t, h = trace["input"][i]
    print(f"\nSensor | fault = {fault} | {case.steps} events starting at 0")
    print(f"Event {i} | {t} C | {h}% humidity | expected code = {trace['expected'][i]}")
    print("Heat above 35 C adds 1. Humidity at least 80% adds 2.\n")
    print(f"{'Method':26} {'Emitted':>7} {'Final':>6}  {'Decision':<10} Grader")
    names = {"select": "Selective replay", "full": "Full replay",
             "rules": "Replay + rules", "tree": "Replay + decision tree"}
    for method, run in trace["runs"].items():
        decision = "ACCEPTED" if run["accepted"] else "BLOCKED"
        grader = "correct" if run["valid"] else "WRONG"
        print(f"{names[method]:26} {run['produced'][i]:7} {run['final'][i]:6}  {decision:<10} {grader}")
    print("\nThe decision applies to the whole workflow. The grader checks the final files.")
    if not trace["runs"]["rules"]["accepted"]:
        print("Blocking leaves the files intact for inspection. It does not repair them.")
    print("Run saved in", trace_path.relative_to(HOME))
    if not args.csv:
        print("Try: python first_run.py --fault tool")
        print("Then: python first_run.py --fault clean")


if __name__ == "__main__":
    main()
