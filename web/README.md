# VeriSense AI simulator

Open `index.html` from the downloaded checkout. The simulator works offline without an API key, Python, or a GPU. Keep the repository structure intact for the paper and recovery lab links.

## Compare the models

1. In **Simulator**, select **Brief misses**, schedule **27001**, and a **5%** check budget. With 449 checks, Online ML catches 82 of 105 errors, Threshold catches 74, and the original ML model catches 69.
2. Select a strategy name or a budget on the chart. Each point represents one of five tested budgets. Open a reading to compare the cached and source values, the batch quota and the ranks. Export the current filter as CSV.
3. Choose **All 10** to recompute pooled UCI counts for seven strategies. **Study results** shows the original six methods from the archived UCI and Intel Lab study. Intel is available as saved results only.

## How Online ML works

This experimental extension uses two online logistic regressions with AdaGrad updates. One learns changes in the heat flag (above 35 °C), the other learns changes in the humidity flag (at least 80%). Both start over for every replay. When an update arrives, each learner compares the new flag with earlier delivered flags 1, 2, 4, 8 and 12 hours back, where available. A missing update never provides a training target. Gaps clear the cache and the short history while preserving learned weights.

Features include distance to the actual alert boundary scaled by the square root of age, log age, alert state, signed recent movement, and cyclical time-of-day terms. The hourly scales of 1.6 °C and 5 relative humidity points are assumptions. The score p(heat change) + p(humidity change) - p(heat change) × p(humidity change) is a ranking heuristic. Its calibration and independence assumptions are unverified. Fresh outputs rank last because the simulation can only produce errors after a miss.

Every method selects the same number of checks per closed 100-row batch, with shared tie keys. A 91-row tail gets four checks at 5%. The online model adapts to the local trace, while the original boosting model remains frozen. The comparison therefore includes the effect of adaptation. Only the offline audit uses the hidden source values.

## Results on 8,991 hourly UCI readings

All rows below pool ten simulated refresh schedules. Each method gets 890 checks per profile at 1% and 4,490 checks at 5%. The numbers count incorrect alerts found.

| Schedule seeds | Misses | Budget | Errors | ML model | Threshold | Online ML |
|---|---|---:|---:|---:|---:|---:|
| 27001–27010 | Brief | 1% | 1,013 | 190 | 211 | 293 |
| 27001–27010 | Bursty | 1% | 2,592 | 207 | 194 | 303 |
| 27001–27010 | Brief | 5% | 1,013 | 653 | 711 | 802 |
| 27001–27010 | Bursty | 5% | 2,592 | 880 | 814 | 1,203 |
| 28001–28010 | Brief | 5% | 953 | 657 | 693 | 775 |
| 28001–28010 | Bursty | 5% | 2,506 | 844 | 796 | 1,218 |

The extra seeds check sensitivity to other miss schedules on the same trace. These observations supported earlier analysis, so treat this as exploratory. Confirm performance on a new sensor or time period before making deployment claims. The hourly features need adjustment for sub-hourly data. The new results are separate from the manuscript.

## Reproduce

From the repository root, run the following commands with Node.js and Python 3.12.

```bash
node web/verify.cjs
python3 research/verisense/ml/online_sensor.py > /tmp/online.csv
diff -u web/online_reference.csv /tmp/online.csv
```

The browser check verifies the 600 [original counts](../research/verisense/manuscript/evidence/uci_per_seed.csv) and 100 [online counts](online_reference.csv) against the Python references. It also checks quotas, hidden-value isolation and unchanged scores under truncation.

To repeat the additional schedules on Linux or WSL, [train a local Step 9 model](../research/verisense/docs/REPRODUCE.md) and run `python3 ml/online_comparison.py --run9 YOUR_STEP9_FOLDER > extra.csv` from `research/verisense`. The script uses the original six rankings and ties, then adds Online ML. Load only models trained locally.

The filtered temperature and relative humidity data in `data.js` are adapted from S. De Vito, [Air Quality](https://doi.org/10.24432/C59K5F), UCI Machine Learning Repository, 2008, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Refresh failures are simulated.
