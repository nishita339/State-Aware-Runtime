# VeriSense AI research build · Linux learning path

Start with **VeriSense-Roadmap.html**. The eight-week plan separates measured pilots from proposed AI/ML work. This is a standalone working copy based on the VeriSense AI Lab package. It does not change GitHub.

## First session

Open an Ubuntu or Linux Bash terminal. If you already extracted the project, enter the folder containing this README and run `bash linux_check.sh`. Or copy the same read-only commands directly from the roadmap. Stop here until you know your Linux release, Python version and available resources. The new runtime exercises require Python 3.10+ with SQLite. No network access or GPU is required.

## After the environment check

Example for an archive already in your Linux Downloads directory. Use the actual download path on WSL. Choose a fresh folder. Run each block separately. If anything fails, inspect the error before continuing.

```bash
mkdir "$HOME/verisense-study" && cd "$HOME/verisense-study"
python3 -m zipfile -e "$HOME/Downloads/VeriSense-Recovery.zip" .
cd VeriSense-Recovery
python3 -m venv .venv
source .venv/bin/activate
```

The first experiments work without installing packages.

```bash
python3 my_first_check.py
python3 first_run.py
python3 first_run.py --fault tool
```

See [the sensor lab](../SENSOR_LAB.md) and [the original pilot](../PILOT.md). Keep separate datasets and claims. For a first edit, copy `my_first_check.py` to `practice.py` and change the humidity boundary from ≥80 to >80 in the copy. Predict which two examples fail. Restore the rule and add one test of your own.

## Week 3 · Recovery

```bash
python3 recovery_demo.py --scenario crash_before
python3 recovery_demo.py --scenario crash_after
python3 recovery_demo.py --scenario revised_after
python3 -m unittest tests.test_ticket_recovery
```

Each demonstration creates a new `runs/recovery-…` directory. Inspect `guarded/trace.json` and `lookup/trace.json`. Look at local state before recovery, then the service records and decision. To rerun the complete comparison and check all three archived CSV files, use `python3 recovery_demo.py --study --workers 2`. Refresh the bundled roadmap from archived data with `python3 -m recovery_lab.render`. Optional third-party dependencies for the project-wide tests are covered in PILOT.md.

### Code map

- `src/state_aware_runtime/durable_ticket.py` adds a single-operation adapter with revision-checked commits, report validation and an intent journal. It reuses the lab's sensor predicate. This adapter runs separately from the original planning loop.
- `recovery_lab/service.py` simulates a provider with a second database. No network, email, payment or real ticket is involved. Never attach the blind retry baseline to an actual service.
- `recovery_lab/worker.py` exits only the disposable first-attempt child at a requested boundary. The parent reopens both files. A crash after the service write is before local confirmation. A lost response is a separate schedule.
- `recovery_lab/study.py` pairs all five methods on the same 15 synthetic sequences and 11 schedules. A trusted correction changes row 2 after an interruption in two schedules. The lengths 10, 50 and 100 count input rows, not reasoning steps.
- `recovery_lab/grade.py` independently derives the required final report after each decision. Verification requires a current local report, receipt and exactly one matching service record. Conflict and unresolved outcomes count as incomplete. Duplicate counts overlap false success.
- `recovery_results/` contains the archived tables, failures, and 55 example traces for size 10 and seed 0. All runs have a maximum of two dispatch intents and one lookup. Actual reads and writes are reported separately.

### Research boundaries

The durable store assumes one trusted writer, controlled inputs, immutable report versions and a synchronous simulated service. Only definitive absence permits a fresh send in the guarded method. A real provider may have delayed requests or stale reads. Provider key reuse requires service support from the first request. An obsolete ticket is flagged and retained. No compensation, live LLM, hardware failure, distributed atomic commit or production isolation was tested. Policy totals reflect the chosen schedules and are not estimates of real failure rates.

The roadmap's proposed selective verification study needs new development and evaluation traces. The sensor tree and controlled ticket tests are separate prerequisites. Avoid using any grader fields, policy decisions, injected conditions or later observations as predictors. Keep all variants of one task in one split and record AI assistance before publication.
