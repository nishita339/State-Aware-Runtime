# VeriSense AI research edition

**When a Checkpoint Preserves the Wrong Answer**

A reproducible recovery study for Nishita Singh's [State-Aware Runtime](https://github.com/nishita339/VeriSense-AI/tree/0474b2f33c2d2d7bdbb61b1f0beeed59bb7ea4f4). This standalone working copy includes the MIT-licensed Python runtime, a study harness, new tests, data and a four-page draft. The public branch has not been changed. The original deployment examples, promotional claims and prior manuscript are omitted from this edition.

## Run this first

Extract the ZIP fully to a writable folder, for example `C:\VeriSense AI`. Use Python 3.12 if possible. The deterministic studies need only the Python standard library, no API key and no GPU.

- **Windows** — double-click `Pilot_Quick.bat`. It verifies the included data and runs a 100-execution example. Double-click `Reproduce_Windows.bat` to regenerate and compare both complete studies.
- **Terminal** — open the extracted project folder and run the commands below. On Windows you can replace `python` with `py -3.12`.

```sh
python run_study.py
python run_study.py --full --workers 2
```

The first command uses one small workload for its quick example. The second runs 4,500 matched executions and 2,406 additional position tests. It writes under `runs/reproduction` and compares all seven CSVs with `results`. A successful final check says `Verified 4500 matched trials and 2406 position tests.` Results from a quick run must never be substituted for the full matrix. A run can take several minutes depending on local file I/O. During a full run the first table appears after all 4,500 main executions complete.

## What to show your guide

This historical pilot predates the [current manuscript](manuscript/VeriSense-Manuscript.pdf). See [the pilot](paper/main.pdf) for earlier recovery results.

> Socho temperature 36°C hai aur humidity 70% hai. Rule ke hisaab se alert code 1 banna chahiye. Agar tool galti se 2 likh de aur checkpoint bhi 2 save kare, restore karne par file bilkul match karegi. Phir bhi answer galat hai. Isliye hum teen alag cheezein measure karte hain. File wapas aayi? Runtime ne “done” accept kiya? Original input ke hisaab se answer sahi tha?

Open [the per-condition comparison](results/faults.csv). Filter `fault` to `before`, then `tool`, then `persistent`. Compare `delta_verify`, `select_verify`, `probe_4` and `rebuild_verify`. A repeatable defect survives all of them. The most useful second figure is the position sweep on page four. A fixed sample covers a smaller share of the work as the files grow.

## Three commands for a supervisor demo

```sh
python demo.py
python demo.py --policy rebuild_verify
python demo.py --policy rebuild_verify --fault persistent
```

The first command shows an accepted but incorrect sensor output. The second repairs that transient error. The third reproduces the error on every computation, including the full replay. Each run preserves its input rows, receipts, files, decision and audit events under a fresh folder inside `runs`.

## How to interpret a row

Each row in [trials.csv](results/trials.csv) has a workload, step count, seed, condition, cut, policy and observed action count. The same 45 base workloads are reused throughout. A scripted proposer executes the designated actions through `StatefulRuntime.run`. A scoped adapter calls VeriSense AI checkpoint and rollback classes for the tool's state inside one subtask. Automatic runtime checkpoints are disabled in this experiment. There is no model inference, cloud service, external API action, process kill or benchmark against a named agent framework.

| Column | Meaning |
|---|---|
| `accepted` | The runtime allowed completion after the scheduled actions. |
| `valid` | A separate grader recomputed the required files from original inputs after the decision. |
| `correct_accept` | Valid output accepted. |
| `false_accept` | Incorrect output accepted. |
| `correct_reject` | Incorrect output rejected. |
| `false_reject` | Valid output rejected. |
| `prefix_replayed`, `probes`, `extra_evals` | Additional transform calls for replay, sampling and their sum. |
| `probe_hits` | Number of partitions in which a sampled value disagreed. |
| `copy_bytes`, `rewrite_bytes` | Payload saved as extra file copies and rewritten during repair. Hashes, reads and ordinary appends are excluded. |

The last four decision outcomes are mutually exclusive. To compute a false acceptance **share per trial**, divide false acceptances by all runs of that policy. To compute a **conditional false positive rate**, divide by false acceptances plus correct rejections when nonzero. These denominators change after a successful repair. Always show counts.

## Research code

| Path | Purpose |
|---|---|
| `src/state_aware_runtime/partition_recovery.py` | Captures ordered receipts, restores copies or regenerates selected partitions and samples earlier records. |
| `benchmarks/workflows.py` | Builds synthetic inputs, injects named faults and runs the real VeriSense AI loop with a scripted proposer. |
| `benchmarks/oracle.py` | Grades the final workspace using separate task logic. |
| `benchmarks/run_experiment.py` | Defines the matched cases, validates measured steps and derives summaries. |
| `benchmarks/sweep.py` | Moves one transient error to every eligible earlier position for two budgets. |
| `benchmarks/verify.py` | Validates outcome accounting, sweep predictions, aggregates and reproduction equality. |
| `benchmarks/local_judge.py` | Optional local model comparison for future work. No model results are included. |
| `results/` | Trial rows, condition, domain and horizon summaries, metadata and follow-up data. |
| `paper/` | LaTeX, compiled paper, generated table, chart, and the script to regenerate both. |

### Unit and integration tests

For the whole test suite use an isolated Python environment. The optional dependencies below are for pytest, the inherited API tests and the plot generator. You can skip this section to run the offline study.

```sh
python -m venv .venv
```

Activate with `.venv\Scripts\activate.bat` in Windows Command Prompt or `source .venv/bin/activate` in Bash. Then run the following.

```sh
python -m pip install -e ".[dev]" matplotlib "httpx[socks]"
python -m pytest -q
python paper/generate.py
```

Use `paper/main.tex` as the main file in Overleaf with `coverage.pdf` and `table.tex` beside it, or run `pdflatex main.tex` twice from `paper`. The chart is already included. The command `python paper/generate.py` regenerates it from the archived CSVs. The text discussion is written by hand and should be checked against every new experiment.

**Verification context.** Linux x86-64, CPython 3.12.16, pytest 9.2.0, pytest-asyncio 1.5.0, FastAPI 0.141.1, httpx 0.28.1, matplotlib 3.10.8. Windows launchers are convenience scripts. The Python commands were tested on Linux. Cross-version random number behavior can differ. Recheck with the reference Python version if bytes differ.

**Scope.** Use a private, temporary output directory and one writer. Replay assumes stable, indexed inputs, a deterministic computation and no external side effects. Atomic file replacement does not provide an atomic transaction across files. Do not use this demonstration to replay purchases, messages or remote writes. The inherited server, SDK and demo agents are outside the evidence of this study.
