"""Reproduce with python -m benchmarks.run_experiment or python benchmarks/run_experiment.py."""
import argparse
import csv
import hashlib
import json
import logging
import platform
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import product
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from benchmarks.workflows import Case, DOMAINS, FAULTS, POLICIES, run_one

MEASURES = ("correct_accept", "false_accept", "false_reject", "correct_reject",
            "actions", "prefix_replayed", "probes", "probe_hits", "extra_evals", "files_rewritten", "copy_bytes", "rewrite_bytes")


def design(quick=False):
    for d, h, s, f in product(DOMAINS[:1] if quick else DOMAINS,
                              [10] if quick else [10, 50, 100],
                              range(1 if quick else 5), FAULTS):
        for p in POLICIES:
            yield (Case(d, h, s, f), p)


def summarize(rows, group):
    totals = {}
    for row in rows:
        key = tuple(row[k] for k in group)
        total = totals.setdefault(key, Counter())
        total["trials"] += 1
        for name in MEASURES:
            total[name] += int(row[name])
    return [{**dict(zip(group, key)), **data} for key, data in totals.items()]


def write_csv(path, rows):
    with path.open("w", encoding="utf8", newline="") as f:
        writer = csv.DictWriter(f, list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def validate(rows, quick=False):
    fields = ["domain", "steps", "seed", "fault", "policy"]
    expected = {(c.domain, str(c.steps), str(c.seed), c.fault, p) for c, p in design(quick)}
    actual = {tuple(str(r[k]) for k in fields) for r in rows}
    if actual != expected or len(rows) != len(expected):
        raise ValueError("Missing, duplicated or unmatched trial")
    for r in rows:
        h, seed, v, a = (int(r[x]) for x in ("steps", "seed", "valid", "accepted"))
        if (int(r["actions"]) != h or int(r["cut"]) != Case(r["domain"], h, seed, r["fault"]).cut
                or a not in (0, 1) or v not in (0, 1)
                or [int(r[k]) for k in MEASURES[:4]] != [v*a, (1-v)*a, v*(1-a), (1-v)*(1-a)]):
            raise ValueError(f"Inconsistent trial: {r}")


def quiet():
    logging.getLogger("state_aware_runtime").setLevel(logging.ERROR)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--out", type=Path, default=ROOT / "runs")
    args = parser.parse_args()
    if not 1 <= args.workers <= 16:
        parser.error("use 1 to 16 workers")
    jobs = list(design(args.quick))
    print(f"Running {len(jobs)} matched trials. No network or model calls.", flush=True)
    quiet()
    if args.workers == 1:
        rows = list(map(run_one, jobs))
    else:
        with ProcessPoolExecutor(max_workers=args.workers, initializer=quiet) as pool:
            rows = list(pool.map(run_one, jobs, chunksize=12))
    validate(rows, args.quick)
    args.out.mkdir(parents=True, exist_ok=True)
    write_csv(args.out / "trials.csv", rows)
    table = summarize(rows, ["policy"])
    for name, keys in [("summary", ["policy"]), ("faults", ["fault", "policy"]),
                       ("horizons", ["steps", "policy"]), ("domains", ["domain", "policy"])]:
        write_csv(args.out / f"{name}.csv", summarize(rows, keys))
    meta = {"python": platform.python_version(), "os": platform.system(),
            "arch": platform.machine(), "base": "0474b2f33c2d2d7bdbb61b1f0beeed59bb7ea4f4",
            "quick": args.quick, "workers": args.workers, "rows": len(rows),
            "model": None, "design": "deterministic matched fault matrix",
            "checksums": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(args.out.glob("*.csv"))}}
    (args.out / "metadata.json").write_text(json.dumps(meta, indent=2)+"\n", encoding="utf-8")
    print("Policy            trials    valid yes    invalid yes   valid no    invalid no")
    for r in table:
        print(f'{r["policy"]:<17} {r["trials"]:>5} {r["correct_accept"]:>10} '
              f'{r["false_accept"]:>13} {r["false_reject"]:>12} {r["correct_reject"]:>12}')
    print(f"Saved trial data in {args.out}")


if __name__ == "__main__":
    main()
