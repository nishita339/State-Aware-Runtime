# VeriSense AI · Verification study

[Project overview](../../README.md) · [Browser simulator](../../web/) · [Runtime guide](../../docs/runtime.md)

A cached reading can be old and still produce the right answer. When only a fraction of outputs can be verified, two choices matter. How should workflows share checks? Which outputs deserve the first check?

[Read the manuscript](manuscript/SADR-Manuscript.pdf) · [Inspect the evidence](manuscript/evidence/) · [Reproduce the experiments](docs/REPRODUCE.md)

## What the experiments show

**Sharing a budget.** With the same boosting model and 900 checks on 4,500 synthetic outputs, a fixed quota caught 380 of 567 errors. Sharing capacity across six runs caught 471. Overall recall rose by 16.05 percentage points, while sensor coverage fell from 18 to 14 of 26 errors. Keeping transfers within domains caught 421 errors overall, including 24 sensor errors. [Counts by domain](manuscript/evidence/metrics.csv)

**Ranking within a budget.** We transferred the model to 282,866 later readings in the Intel Lab dataset. The refresh failures are simulated. Each profile reuses one trace under ten delivery schedules. At the primary 1% budget, every method checks 2,828 outputs per schedule.

| Ranking | Brief failures, recall | Bursty failures, recall |
|---|---:|---:|
| Threshold distance | 55.78% | 38.95% |
| Hybrid rank sum | 51.16% | 36.92% |
| Transferred boosting | 47.30% | 33.33% |

![Six rankings on the Intel Lab trace at budgets of 1, 2, 5, 10 and 20 percent](docs/figures/recall_by_budget.png)

[Precision and recall for all six methods](manuscript/evidence/all_budgets.csv) · [Paired comparisons](manuscript/evidence/paired_bootstrap.csv)

The threshold rule had the highest recall at 1% but precision was only 1.28% for brief and 1.15% for bursty failures. The intervals describe variation across refresh schedules on this trace. The experiments do not establish performance at other sites, end-to-end LLM accuracy or online latency.

## Quick start

Use Linux or WSL Ubuntu, Python 3.12 and a CPU. From the Git repository root, run

```bash
cd research/sadr
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements-research.txt
python scripts/check.py
python -m unittest tests.test_external
```

The offline check verifies file hashes, runs 14 regression tests, and recomputes the paired comparisons from archived counts. It prints `SADR_STEP24_OK`. The separate external test command adds three UCI checks. For a new end-to-end run in a clean copy use `python scripts/reproduce.py`. This downloads approximately 34 MB of sensor data. [Detailed instructions](docs/REPRODUCE.md)

## Where to start

| Location | Purpose |
|---|---|
| [ml](ml/) | Synthetic generator, grouped model selection, budget allocation and temporal evaluation |
| [manuscript](manuscript/) | Current article, LaTeX sources, tables, figures and reference records |
| [src/state_aware_runtime](src/state_aware_runtime/) | Runtime and recovery components |
| [benchmarks](benchmarks/) and [lab](lab/) | Scripted workflows and task checks |
| [tests](tests/) | Runtime and research regression tests |
| [llm](llm/) | Optional Ollama tool-dispatch pilot, excluded from both paper benchmarks |
| [paper](paper/) and [recovery_lab](recovery_lab/) | Historical replay and ticket-recovery pilots |

## Provenance and status

Research manuscript by Nishita Singh, Rajasthan Technical University, Kota. The study retains the original SADR identifier in its scripts and evidence. Manuscript review and publication are pending. AI assistance is disclosed in the manuscript.

[Intel Lab Data](https://db.csail.mit.edu/labdata/labdata.html) is credited to Peter Bodik, Wei Hong, Carlos Guestrin, Sam Madden, Mark Paskin and Romain Thibaux. The original sensor archive and model binaries are excluded. The [MIT license](LICENSE) covers project code. Dataset and third-party materials retain their respective terms.

## Additional external evaluation

[UCI Air Quality transfer and CPU profiling](external/README.md) reports a separate follow-up using the frozen model. [Local timing records](external/local/performance.csv) should be interpreted on the measured host.
