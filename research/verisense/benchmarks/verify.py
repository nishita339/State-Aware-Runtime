"""Check the complete archived matrix, sweep and summaries against regenerated CSV files."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
from benchmarks.run_experiment import ROOT, validate, summarize, MEASURES
from benchmarks.sweep import check


def read(path):
    with path.open(encoding="utf8", newline="") as f:
        return list(csv.DictReader(f))


def check_table(rows, keys, path):
    expected = [{k: str(v) for k, v in r.items()} for r in summarize(rows, keys)]
    if read(path) != expected:
        raise ValueError(f"Bad aggregate {path.name}")


def verify(folder):
    trials = read(folder/"trials.csv")
    positions = read(folder/"sweep"/"positions.csv")
    validate(trials)
    check(positions)
    for r in trials + positions:
        if (int(r["extra_evals"]) != int(r["probes"]) + int(r["prefix_replayed"])
                or sum(int(r[m]) for m in MEASURES[:4]) != 1 or int(r["steps"]) != int(r["actions"])):
            raise ValueError("bad accounting")
    for name, keys in [("summary", ["policy"]), ("faults", ["fault", "policy"]),
                       ("horizons", ["steps", "policy"]), ("domains", ["domain", "policy"])]:
        check_table(trials, keys, folder / f"{name}.csv")
    check_table(positions, ["steps", "policy"], folder / "sweep" / "sweep_summary.csv")
    meta = json.loads((folder/"metadata.json").read_text(encoding="utf8"))
    for name, digest in meta["checksums"].items():
        if hashlib.sha256((folder/name).read_bytes()).hexdigest() != digest:
            raise ValueError("checksum mismatch")
    for name in ["trials.csv","summary.csv","faults.csv","domains.csv","horizons.csv",
                 "sweep/positions.csv","sweep/sweep_summary.csv"]:
        if (folder/name).read_bytes() != (ROOT/"results"/name).read_bytes():
            raise ValueError(f"Does not match archived result: {name}")
    print(f"Verified {len(trials)} matched trials and {len(positions)} position tests.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", type=Path, default=ROOT/"results")
    verify(ap.parse_args().dir)
