# State-Aware Durable Runtime (SADR)

**Which stale outputs should a runtime check?**

A sensor last reported 36 °C, but the current temperature is 35 °C. Replaying the cached reading reproduces the original heat alert exactly. Is the alert still correct? SADR studies how to spend a limited number of source checks on questions like this.

[Read the 10-page manuscript](research/sadr/manuscript/SADR-Manuscript.pdf) · [Explore the study](research/sadr/) · [Inspect the evidence](research/sadr/manuscript/evidence/) · [Reproduce the results](research/sadr/docs/REPRODUCE.md)

**Nishita Singh** · Computer Science and Engineering, Rajasthan Technical University, Kota, India  
Research manuscript, version 3 · 31 December 2026 · Peer review and publication pending

## What changes when workflows share checks?

We generated 30,000 synthetic outputs across 300 source workflows. In the held-out split, the same learned model ranked 4,500 outputs for 900 checks. Allowing a group of six runs to share checks raised overall recall by **16.05 percentage points**, but it also moved checks away from sensors.

| Allocation | Errors caught out of 567 | Overall recall | Sensor errors caught out of 26 |
|---|---:|---:|---:|
| Fixed, 10 checks per run | 380 | 67.02% | 18 |
| Shared across domains, 5–15 per run | 471 | 83.07% | 14 |
| Shared within each domain, 5–15 per run | 421 | 74.25% | 24 |

The gain from sharing across domains had a paired 95% bootstrap interval of 12.80 to 19.27 percentage points across 15 windows. [Domain breakdown](research/sadr/manuscript/evidence/metrics.csv) · [Paired comparisons](research/sadr/manuscript/evidence/paired.csv)

## Which ranking works with one check per 100 outputs?

We held the quota fixed and transferred the synthetic model to two logged sensor traces. We simulated refresh failures under ten schedules per profile. The table shows pooled error recall, the fraction of erroneous outputs selected for checking.

| Trace | Failure pattern | Threshold distance | Boosting | Hybrid rank sum |
|---|---|---:|---:|---:|
| Intel Lab, 282,866 test readings | Brief | **55.78%** | 47.30% | 51.16% |
| Intel Lab | Bursty | **38.95%** | 33.33% | 36.92% |
| UCI Air Quality, 8,991 hourly readings | Brief | **20.83%** | 18.76% | 20.43% |
| UCI Air Quality | Bursty | 7.48% | **7.99%** | **7.99%** |

![Recall by verification budget on the Intel Lab test trace for six ranking policies under brief and bursty failures](research/sadr/docs/figures/recall_by_budget.png)

The threshold rule led in three of four settings at 1%. On UCI under bursty failures, even perfect ranking could catch at most 890 of 2,592 pooled errors before batch constraints. Replaying a trace under multiple schedules does not create independent deployments. These experiments measure offline selection. They do not establish live recovery reliability or LLM accuracy.

[All Intel budgets](research/sadr/manuscript/evidence/all_budgets.csv) · [All UCI budgets](research/sadr/manuscript/evidence/uci_summary.csv) · [Timing measurements](research/sadr/external/local/performance.csv)

## Verify the study

Use Linux or Ubuntu under WSL with Python 3.12. From the repository root, run the following commands in Bash.

```bash
cd research/sadr
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements-research.txt
python scripts/check.py
python -m unittest tests.test_external
```

After installation, these checks run offline. They verify the archived evidence and exercise 17 regression tests. No GPU, Ollama server or API key is needed.

For a full rebuild, start in a fresh research directory with the environment above activated.

```bash
python scripts/reproduce.py
```

This rebuilds the synthetic and Intel studies. Use the Step 9 run ID printed after `SADR_REBUILD_OK` in place of `YOUR_RUN_ID` for the UCI follow-up.

```bash
python ml/external_step27.py --run9 YOUR_RUN_ID
```

Only load a model you trained locally. The rebuild downloads the source datasets if needed. [UCI protocol and timing boundaries](research/sadr/external/README.md)

## Repository guide

| Path | Purpose |
|---|---|
| [src/state_aware_runtime](src/state_aware_runtime/) | Original runtime, state management, contracts and recovery |
| [examples](examples/) · [deploy](deploy/) · [tests](tests/) | Runtime examples, deployment configuration and tests |
| [research/sadr/ml](research/sadr/ml/) | Research data generation, ranking, verification and profiling |
| [research/sadr/llm](research/sadr/llm/) | Separate local tool-dispatch pilot |
| [research/sadr/manuscript](research/sadr/manuscript/) | Current PDF, LaTeX source and evidence tables |
| [research/sadr/tests](research/sadr/tests/) | Research and runtime regression tests |

The top-level runtime and the research snapshot share this branch. Run paper experiments from `research/sadr`. The original [runtime guide](https://github.com/nishita339/State-Aware-Runtime/blob/0474b2f33c2d2d7bdbb61b1f0beeed59bb7ea4f4/README.md) documents the earlier version. The current manuscript and the evidence linked here supersede earlier benchmark claims for this study.

## Data and license

- [Intel Lab Data](https://db.csail.mit.edu/labdata/labdata.html) by Peter Bodik, Wei Hong, Carlos Guestrin, Sam Madden, Mark Paskin and Romain Thibaux.
- [Air Quality](https://doi.org/10.24432/C59K5F) by S. De Vito, UCI Machine Learning Repository, 2008, CC BY 4.0. The study uses temperature and relative humidity.

Project code is distributed under the [MIT license](LICENSE). Third-party data retain their respective terms. The manuscript describes the use of AI assistance.
