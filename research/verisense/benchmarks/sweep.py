"""Follow-up sensitivity study. Vary only the location of a transient error."""
import argparse
import sys
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory
from itertools import product

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src")]
from benchmarks.run_experiment import quiet, write_csv, summarize
from benchmarks.workflows import DOMAINS, PROBES, Case, trial


def jobs():
    for d, h, s, p in product(DOMAINS, (10, 50, 100), range(5), PROBES):
        c = Case(d, h, s, "tool")
        for i in range(c.cut):
            yield c, p, i


def run(job):
    c, p, i = job
    with TemporaryDirectory(prefix="verisense-pos-") as root:
        return {**trial(c, p, Path(root), i), "position": i}


def check(rows):
    groups = defaultdict(list)
    for r in rows:
        groups[r["domain"], int(r["steps"]), int(r["seed"]), r["policy"]].append(r)
    if len(groups) != len(DOMAINS)*3*5*len(PROBES):
        raise ValueError("missing or extra groups")
    for (d, h, s, p), group in groups.items():
        k = Case(d, h, s, "tool").cut
        # Every position occurs exactly once. The sample is fixed across positions.
        if sorted(int(r["position"]) for r in group) != list(range(k)):
            raise ValueError("incomplete sweep")
        expected = min(4 * PROBES[p], k)
        if (sum(int(r["correct_accept"]) for r in group) != expected or
                sum(int(r["false_accept"]) for r in group) != k - expected):
            raise ValueError("observations diverged from single-transient prediction")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--out", type=Path, default=ROOT / "runs" / "sweep")
    args = parser.parse_args()
    if not 1 <= args.workers <= 16:
        parser.error("use 1 to 16 workers")
    quiet()
    if args.workers == 1:
        rows = list(map(run, jobs()))
    else:
        with ProcessPoolExecutor(max_workers=args.workers, initializer=quiet) as pool:
            rows = list(pool.map(run, jobs(), chunksize=12))
    check(rows)
    args.out.mkdir(exist_ok=True, parents=True)
    write_csv(args.out / "positions.csv", rows)
    table = summarize(rows, ["steps", "policy"])
    write_csv(args.out / "sweep_summary.csv", table)
    for row in table:
        print(row["steps"], row["policy"], row["correct_accept"], "/", row["trials"])


if __name__ == "__main__":
    main()
