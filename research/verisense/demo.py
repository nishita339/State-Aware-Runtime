"""Keep one run's files and decisions for inspection. No dependencies."""
import argparse
import json
import sys
from pathlib import Path
from tempfile import mkdtemp

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "src"))
from benchmarks.run_experiment import quiet
from benchmarks.workflows import Case, DOMAINS, FAULTS, POLICIES, trial

if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--domain", choices=DOMAINS, default="sensor")
    ap.add_argument("--policy", choices=POLICIES, default="select_verify")
    ap.add_argument("--fault", choices=FAULTS, default="tool")
    ap.add_argument("--steps", choices=[10, 50, 100], type=int, default=10)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    quiet()
    (ROOT / "runs").mkdir(exist_ok=True)
    root = Path(mkdtemp(prefix="demo-", dir=ROOT / "runs"))
    case = Case(args.domain, args.steps, args.seed, args.fault)
    record = trial(case, args.policy, root)
    (root / "record.json").write_text(json.dumps(record, indent=2), encoding="utf8")
    (root / "inputs.json").write_text(json.dumps(case.inputs(), indent=2), encoding="utf8")
    print("Runtime accepted?", bool(record["accepted"]))
    print("Independent grader found valid files?", bool(record["valid"]))
    print("Extra evaluations:", record["extra_evals"])
    print("Input rows, receipts, final files and audit events:", root)
    if case.domain == "sensor" and case.fault in ("tool", "persistent"):
        target = (case.seed * 3 + case.steps) % 4
        a, b = case.inputs()[target]
        value = json.loads((root/"out"/f"part-{target}.jsonl").read_text().splitlines()[0])[1]
        print(f"Event {target}, temperature {a} C, humidity {b}%")
        print("Expected code:", int(a > 35) + 2 * int(b >= 80), "Actual code:", value)
