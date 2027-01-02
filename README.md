# VeriSense AI

**Which outputs should a system double-check when it cannot afford to check them all?**

VeriSense AI ranks workflow outputs for verification when a failed refresh leaves the system working with old data. It compares simple rules with a learned risk model, then measures how many wrong decisions each strategy catches under the same check budget.

[Open live demo](https://nishita339.github.io/VeriSense-AI/) · [Simulator guide](web/README.md) · [Read the manuscript](research/verisense/manuscript/VeriSense-Manuscript.pdf) · [Explore the evidence](research/verisense/manuscript/evidence/) · [Run the runtime](docs/runtime.md) · [Reproduce the study](research/verisense/docs/REPRODUCE.md)

## Why a stale reading can still be right

Suppose a sensor triggers a heat alert above 35 °C. Two devices both last reported 36 °C. Both missed their next refresh.

| Device | Cached value | Current value | Cached decision | Audit |
|---|---:|---:|---|---|
| A | 36 °C | 38 °C | Heat alert | Correct |
| B | 36 °C | 35 °C | Heat alert | False alarm |

Both cached readings have the same age. Only one decision is wrong. Replaying the cached calculation gives the same alert again. Verifying it requires a fresh source value.

## Try it in your browser

Download the **ZIP of this branch**, extract it and open **`web/index.html`** to use the latest simulator offline. The [published site](https://nishita339.github.io/VeriSense-AI/) may show an earlier version until this branch is deployed.

1. Start with **Brief misses**, schedule **27001**, **100 readings** per window and a **5%** budget. With 449 checks, **Ensemble** catches 87 of 105 errors, **Online ML** catches 82, **Threshold** catches 74 and the original **ML model** catches 69.
2. In **Signal explorer**, choose **Next error → Inspect decision**. Look at the source and cached readings, forecast, rank and quota. Select **All 10** to pool schedules or change the review window to see the effect of delay.
3. Use **Import CSV → Download example CSV** to try a local hourly temperature and humidity file. Imported data stays in the browser tab. The simulator generates refresh misses for the replay.

The experimental ensemble adds an adaptive 1–8 hour forecast to Online ML. At a 5% budget with 100-reading windows, it caught 33 more errors under brief misses and 41 more under bursty misses across ten schedules on the same UCI trace. Larger windows delay verification. [Read the protocol, results and limitations](web/README.md).

**Study results** preserves the original six-method comparisons for UCI and Intel Lab. Both use real readings with simulated refresh failures.

## How verification works

```mermaid
flowchart LR
    A[Cached readings and history] --> B[Rank outputs]
    B --> C[Allocate checks]
    C --> D[Verify selected outputs]
    E[Source readings] --> D
    D --> F[Flag incorrect alerts]
```

The original boosting model uses 16 features, including cache age, recent refresh misses, changes in visible readings and distance to alert thresholds. The simulator ranks each completed batch before grading it. Unchecked outputs retain an unknown status until the offline audit.

**Recall** measures the share of all errors caught. **Precision** measures the share of checks that found an error. A high recall can still require many checks per discovery.

## Original research findings

### Sharing checks helped overall but reduced sensor coverage

The synthetic benchmark contains 30,000 outputs from 300 workflows. In the held-out test, the same model ranked 4,500 outputs with 567 errors. Each policy spent exactly 900 checks.

| Allocation policy | Errors caught | Recall | Sensor errors caught |
|---|---:|---:|---:|
| Fixed quota per run | 380 / 567 | 67.02% | 18 / 26 |
| Shared across domains | **471 / 567** | **83.07%** | 14 / 26 |
| Shared within each domain | 421 / 567 | 74.25% | **24 / 26** |

Sharing checks across domains caught **91 additional errors** overall. The recall gain was 16.05 percentage points, with a paired 95% bootstrap interval of 12.80 to 19.27 points across 15 windows. Keeping checks within domains caught ten more sensor errors than unrestricted sharing.

[Domain counts](research/verisense/manuscript/evidence/metrics.csv) · [Paired comparisons](research/verisense/manuscript/evidence/paired.csv)

### A simple rule led in three of four sensor settings

We applied the frozen synthetic model to logged sensor readings. At a 1% budget, the threshold rule prioritizes stale values closest to an alert boundary. The hybrid adds the threshold and model ranks. Values below are pooled recall.

| Trace | Miss pattern | Threshold | Boosting | Hybrid |
|---|---|---:|---:|---:|
| Intel Lab · 282,866 test readings | Brief | **55.78%** | 47.30% | 51.16% |
| Intel Lab | Bursty | **38.95%** | 33.33% | 36.92% |
| UCI Air Quality · 8,991 readings | Brief | **20.83%** | 18.76% | 20.43% |
| UCI Air Quality | Bursty | 7.48% | **7.99%** | **7.99%** |

![Intel Lab error recall across five verification budgets for six ranking methods](research/verisense/docs/figures/recall_by_budget.png)

Each profile reuses a single trace under ten failure schedules. These comparisons measure sensitivity to the simulated schedules. They cannot establish performance on independent deployments or actual outages. Selecting an error for review also leaves the repair step to a separate process.

[Intel results](research/verisense/manuscript/evidence/all_budgets.csv) · [UCI results](research/verisense/manuscript/evidence/uci_summary.csv) · [CPU measurements](research/verisense/external/README.md)

## Verify the results

Run these commands from the repository root in Linux or Ubuntu on WSL with Python 3.12.

```bash
cd research/verisense
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements-research.txt
python scripts/check.py
python -m unittest tests.test_external
```

After installation, the checks verify archived files, recompute aggregate comparisons and run 17 tests offline. For a fresh training run, follow the [reproduction guide](research/verisense/docs/REPRODUCE.md) and the [UCI follow-up](research/verisense/external/README.md).

Run `node web/verify.cjs` from the repository root to compare 600 archived results, 100 Online ML results and a 400-row comparison of Online ML and Ensemble with Python references. The paired comparison reuses the original 100 Online ML results.

## Repository map and technology

The CLI, FastAPI server and experiments share one [runtime implementation](research/verisense/src/state_aware_runtime/). Install from the repository root with `python -m pip install -e ".[dev,server]"`. For direct source use, set `PYTHONPATH=research/verisense/src` instead of `src`. The shared auditor requires exact boolean facts or typed equality checks. A matching substring alone cannot verify a claim.

| Component | What you can explore |
|---|---|
| [Browser lab](web/) | HTML, CSS and JavaScript inference, strategy comparison and CSV export |
| [Verification study](research/verisense/) | Python, pandas, NumPy and scikit-learn for grouped validation, gradient boosting and ranking |
| [Runtime](research/verisense/src/state_aware_runtime/) | Python, SQLite, FastAPI and WebSockets for state, contracts, recovery and inspection |
| [Examples](examples/) · [Tests](tests/) · [Deployment](deploy/) | Local workflows, pytest, Docker and deployment configuration |
| [Agent pilot](research/verisense/llm/) | Optional Ollama and Qwen3 tool-dispatch experiments, separate from the ranking benchmarks |
| [Current manuscript](research/verisense/manuscript/) | PDF, LaTeX, figures and evidence tables |

**Runtime setup.** Use the `verisense` command, `VeriSenseClient` and `VERISENSE_*` environment variables. Reinstall editable packages after updating the checkout. Back up existing data and check your volume names before starting a new Docker deployment. The top-level [paper archive](paper/) contains earlier runtime work.

## Author, data and license

**Nishita Singh** · Computer Science and Engineering, Rajasthan Technical University, Kota, India

The [version 3 manuscript](research/verisense/manuscript/VeriSense-Manuscript.pdf) is a research draft. Peer review and publication are pending.

- [Intel Lab Data](https://db.csail.mit.edu/labdata/labdata.html) by Peter Bodik, Wei Hong, Carlos Guestrin, Sam Madden, Mark Paskin and Romain Thibaux.
- [Air Quality](https://doi.org/10.24432/C59K5F) by S. De Vito, UCI Machine Learning Repository, 2008, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The browser lab includes filtered temperature and humidity readings with simulated misses.
- Project code uses the [MIT license](LICENSE). Third-party materials retain their respective terms.
