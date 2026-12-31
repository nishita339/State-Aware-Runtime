"""Generate offline evidence, a trial ledger and the interactive VeriSense AI Lab."""
from __future__ import annotations
import csv
import json
import os
import sys
import platform
from pathlib import Path
from itertools import product
from collections import Counter, defaultdict
from dataclasses import asdict
from concurrent.futures import ProcessPoolExecutor

HOME = Path(__file__).resolve().parent
sys.path.insert(0, str(HOME / "src"))
from benchmarks.run_experiment import quiet
from benchmarks.workflows import Case, DOMAINS, FAULTS
from lab.model import train
from lab.run import compare

FIELDS = ("actions","accepted","valid","receipt","replay","checked","bytes","files","guard")


def cases():
    for domain, steps, seed, fault in product(DOMAINS, [10,50,100], range(5), FAULTS):
        yield Case(domain,steps,seed,fault)


def atomic_text(file, text):
    tmp = file.with_suffix(file.suffix + ".part")
    tmp.write_text(text, encoding="utf8", newline="\n")
    os.replace(tmp,file)


def make_page():
    study = json.loads((HOME/"lab"/"evidence.json").read_text(encoding="utf8"))
    source = (HOME/"lab"/"template.html").read_text(encoding="utf8")
    if source.count("__RESULTS__") != 1:
        raise ValueError("Missing data marker")
    embed = json.dumps(study,separators=(",",":")).replace("</","<\\/")
    atomic_text(HOME/"VeriSense-Lab.html",source.replace("__RESULTS__",embed))


def build(workers):
    quiet()
    jobs = list(cases())
    rows, study, totals = [], {}, defaultdict(Counter)
    print("Training sensor tree. Running 450 cases across 1,500 policy executions...", flush=True)
    with ProcessPoolExecutor(max_workers=workers,initializer=quiet) as pool:
        for n, (c, trace) in enumerate(zip(jobs, pool.map(compare,jobs,chunksize=3)),1):
            for p, result in trace["runs"].items():
                rows.append({**asdict(c),"cut":c.cut, "policy":p,
                             **{k:result[k] for k in FIELDS}})
                yes, valid = result["accepted"], result["valid"]
                totals[p]["cases"]+=1
                totals[p]["valid_accept" if yes and valid else "wrong_accept" if yes else
                          "wrong_reject" if valid else "invalid_block"]+=1
                totals[p]["replay"]+=result["replay"]
                totals[p]["checked"]+=result["checked"]
            study[f"{c.domain}/{c.steps}/{c.seed}/{c.fault}"] = trace
            if n%50==0:
                print(f"  {n} of {len(jobs)} cases complete", flush=True)
    if len(study)!=450 or len(rows)!=1500:
        raise RuntimeError("Unexpected run count")
    bundle = {"model":train(),"totals":totals,"python":platform.python_version(),"cases":study}
    atomic_text(HOME/"lab"/"evidence.json", json.dumps(bundle,separators=(",",":")))
    csv_path = HOME/"lab"/"trials.csv"
    with csv_path.with_suffix(".part").open("w",encoding="utf8",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=list(rows[0]),lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    os.replace(csv_path.with_suffix(".part"),csv_path)
    for p, counts in totals.items():
        print(p, dict(counts))
    print("Tree on held-out synthetic grid:", train())


if __name__=="__main__":
    import argparse
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workers",type=int,choices=[1,2,3,4],default=2)
    mode=ap.add_mutually_exclusive_group()
    mode.add_argument("--render-only",action="store_true",help="Regenerate the page from saved evidence.")
    mode.add_argument("--data-only",action="store_true",help="Skip HTML generation.")
    args=ap.parse_args()
    if not args.render_only:
        build(args.workers)
    if not args.data_only:
        make_page()
        print("Open VeriSense-Lab.html. Refresh if it was open during the build.")
