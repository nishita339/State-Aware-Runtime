# VeriSense AI · Reproducing the VeriSense AI study

Run these commands inside `research/verisense/` after [setting up the research environment](../README.md#quick-start).

Use a fresh checkout on Linux x86-64 or Ubuntu under WSL. The research environment was tested with CPython 3.12. Install the direct dependencies in [requirements-research.txt](../requirements-research.txt) in an isolated virtual environment. The default experiment needs no GPU, hosted API, Docker or Ollama server.

## Three levels of verification

1. Run `python manuscript/verify.py` with NumPy to check the exported tables and paired bootstrap. No network access is needed.
2. Run `python scripts/check.py` with the research dependencies installed. It checks the listed source and evidence files against the reference manifest and runs the offline test group. For comparison with a previous local execution, append `--local ~/verisense-study/VeriSense-Recovery --run22 YOUR_STEP22_FOLDER_NAME`. Only the four result tables and copies of ML and LLM scripts are compared. Local data stay in place. Script differences are reported separately.
3. Run `python scripts/reproduce.py` to execute the study end to end. The runner discovers new run IDs, trains its own model, checks the synthetic and temporal outputs against the archived values and prints `VERISENSE_REBUILD_OK`. It stops if a previous Step 7 directory exists. For a new run use a fresh copy. After interruption keep the partial copy for inspection. Never load an untrusted joblib file.

## Execution order

| Step | Script in ml/ | Decision or output |
|---|---|---|
| 7 | build_features.py | 300 source workflows with two matched failure profiles, 30,000 event rows |
| 9 | feature_study.py | Five grouped training folds, frozen boosted model and 16 inputs |
| 14 | benchmark_step14.py | Synthetic test allocations, error coverage and simulated repairs |
| 17 | intel_step17.py | Checksummed sensor data, cleaning report, 70/15/15 chronological splits |
| 18 | intel_step18.py | Training-period failure controls |
| 19 | intel_step19.py | Validation rankings using the frozen synthetic model |
| 20 | intel_step20.py | Hybrid validation and fixed test protocol |
| 21 | intel_step21.py | Saved decisions before grading, 600 per-schedule rows |
| 22 | intel_step22.py | Schedule bootstrap, pooled tables, PDF and PNG figures |

Step 9 uses functions from train_risk.py and refits candidates. Running the earlier Step 8 pilot is optional. Step 14 imports some tool modules but performs no LLM inference. Steps 10–13 are separate engineering demonstrations. The historical pilot scripts and Windows launchers are outside this reproduction path.

## Data and evaluation boundaries

Step 17 fetches [the original archive](https://db.csail.mit.edu/labdata/data.txt.gz) or verifies a file already present at `data/intel_lab/data.txt.gz`. SHA-256 is `d99288c8f406ca6604d359ceaa0d8adfffa79e7095061a1e27dc4399f48c7225`. The script preserves empty fields and separates segments after gaps or epoch discontinuities. The 0–50 °C study filter may affect extreme alerts. Test and validation sensors can overlap in identity.

The synthetic comparison uses 15 windows and 10,000 paired draws. The sensor comparison uses 10 schedules on one trace and 50,000 paired draws. Its bootstrap protocol was chosen after examining test counts. See [the synthetic plan](../manuscript/evidence/protocol.txt) and [the temporal plan](../manuscript/evidence/protocol.json). Local execution IDs, file paths and model hashes in these records come from reference runs. Repeated execution checks reproducibility and does not provide a fresh independent test.

## Tests and maintenance

The full runtime suite also requires the server and development extras. From the activated environment run

```bash
python -m pip install -e '.[dev,server]'
python -m pytest -q
```

The GitHub workflow runs offline evidence checks and runtime tests in separate jobs. The full research pipeline is manual. The research manifest fixes the reference version. If you change research inputs or code, document changes and review the resulting evidence before updating the hashes. The check is an integrity comparison, not a digital signature.
