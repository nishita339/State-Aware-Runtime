"""Fault schedules, restart harness, and deterministic metrics for the recovery lab."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import csv
from itertools import product
import json
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

from benchmarks.workflows import Case
from my_first_check import sensor_ok
from state_aware_runtime.durable_ticket import POLICIES, TicketRuntime, codes
from .grade import inspect
from .service import LocalService
from .worker import begin, EXIT

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Schedule:
    first: str = "normal"
    crash: str = ""
    evidence: str = "full"
    revise: bool = False


SCENARIOS = {
    "clean": Schedule(),
    "request_lost": Schedule("drop"),
    "ack_lost": Schedule("lost"),
    "crash_before": Schedule(crash="before"),
    "crash_after": Schedule(crash="after"),
    "crash_committed": Schedule(crash="committed"),
    "unknown_absent": Schedule("drop", evidence="unavailable"),
    "unknown_present": Schedule("lost", evidence="unavailable"),
    "revised_before": Schedule(crash="before", revise=True),
    "revised_after": Schedule(crash="after", revise=True),
    "id_only": Schedule("lost", evidence="id_only"),
}
MEASURES = ("verified","false_success","unresolved","conflict","duplicate_run",
            "extra_tickets","stale_ticket","tickets","writes","reads","worker_exit")


def run_case(folder, policy, scenario, size=10, seed=0):
    """One input, one condition, one policy. A private folder per execution."""
    folder = folder.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    cfg = SCENARIOS[scenario]
    op = f"incident-{size}-{seed}"
    initial = list(Case("sensor", size, seed, "clean").inputs())
    job = dict(op=op, rows=initial, policy=policy, first_call=cfg.first, crash=cfg.crash)
    exit_code = 0
    if cfg.crash:
        child = subprocess.run([sys.executable, "-S", "-m", "recovery_lab.worker", str(folder)],
                               input=json.dumps(job), text=True, cwd=ROOT, capture_output=True, timeout=45)
        exit_code = child.returncode
        if exit_code != EXIT[cfg.crash]:
            raise RuntimeError(f"Worker exit {exit_code}, expected {EXIT[cfg.crash]}: {child.stderr}")
    else:
        begin(folder, job)
    # Reconstruct from the durable store without injecting the schedule into the policy.
    runtime = TicketRuntime(folder, LocalService(folder, evidence=cfg.evidence), sensor_ok)
    pre, _ = runtime.read()
    latest = initial.copy()
    if cfg.revise:
        # A trusted correction arrives before recovery. Flip a temperature flag.
        t, h = latest[2]
        latest[2] = (35 if t > 35 else 36, h)
        if not runtime.publish(1, latest, codes(latest)):
            raise RuntimeError("Could not publish trusted correction")
    runtime.recover()
    metrics, trace = inspect(folder, op, latest, 1 + int(cfg.revise))
    row = dict(size=size, seed=seed, scenario=scenario, policy=policy,
               worker_exit=int(bool(exit_code)), **metrics)
    trace.update(metrics=row, initial=initial, latest=latest, before_recovery=pre, exit_code=exit_code)
    return row, trace


def summarize(rows):
    out = []
    for p in POLICIES:
        subset = [r for r in rows if r["policy"] == p]
        out.append(dict(policy=p, runs=len(subset),
                        **{key:sum(r[key] for r in subset) for key in MEASURES}))
    return out


def save_csv(path, rows):
    with path.open("w", newline="", encoding="utf8") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def single(args):
    size, seed, scenario, policy = args
    with TemporaryDirectory(prefix="verisense-case-") as tmp:
        return run_case(Path(tmp)/"experiment", policy, scenario, size, seed)


def study(out, workers):
    spec = list(product((10,50,100), range(5), SCENARIOS, POLICIES))
    rows, examples, failures = [], {}, []
    print(f"Scheduling {len(spec)} runs. The isolated worker is interrupted at fixed boundaries.", flush=True)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = [pool.submit(single, args) for args in spec]
        for i, (params, future) in enumerate(zip(spec, jobs), start=1):
            try:
                row, trace = future.result()
            except Exception as exc:
                failures.append({"case":params,"error":str(exc)})
                continue
            rows.append(row)
            if params[:2] == (10, 0):
                examples[f"{params[2]}/{params[3]}"] = trace
            if i % 100 == 0:
                print(f"  {i} runs evaluated", flush=True)
    if rows:
        save_csv(out/"trials.csv", rows)
    (out/"errors.json").write_text(json.dumps(failures, indent=2), encoding="utf8")
    if failures or len(rows) != len(spec):
        raise RuntimeError(f"Incomplete study, see {out / 'errors.json'}")
    totals = summarize(rows)
    save_csv(out/"summary.csv", totals)
    save_csv(out/"by_scenario.csv", [dict(scenario=s, **row) for s in SCENARIOS
             for row in summarize([r for r in rows if r["scenario"] == s])])
    (out/"examples.json").write_text(json.dumps(examples, indent=2), encoding="utf8")
    (out/"environment.json").write_text(json.dumps({"python":platform.python_version(),
             "os":platform.system(),"workers":workers,"scheduled":len(spec)},indent=2), encoding="utf8")
    return totals

