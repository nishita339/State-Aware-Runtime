# VeriSense AI simulator

Open `index.html` from the downloaded checkout. The simulator works offline without an API key, Python, or a GPU. Keep the repository structure intact for the paper and recovery lab links.

## Compare the models

1. Start with **Brief misses**, schedule **27001**, **100 readings** and a **5%** budget. With 449 checks, **Ensemble** catches 87 of 105 errors, **Online ML** catches 82, **Threshold** catches 74 and the original **ML model** catches 69.
2. In **Signal explorer**, switch between temperature and humidity. Scrub the timeline or click **Next error** and **Inspect decision**. Compare what the sensor measured with the cached input, the model scores and the number of available checks. The source is revealed after ranking.
3. Change the budget or pick another strategy. Use **Alert audit** for a filtered CSV. **All 10** pools counts across ten failure schedules and enables summary export. The **Study results** tab shows the archived six-method UCI and Intel Lab comparisons. Only saved results are available for Intel.
4. Compare **100** and **500** readings per window. A score uses observations available up to that timestamp, while selection requires the window to close. The median wait measures time from each source timestamp to the last timestamp of its batch, including any gaps. This is an offline review tool.

## Try a sensor CSV

Click **Import CSV → Download example CSV** for 240 synthetic readings. Select the example file or replace it with your own. The simulator reads the file in the tab. **Remove local data** clears the custom dataset. No server receives the readings.

```csv
timestamp,temperature,humidity
2026-07-01 10:00,34.5,73
2026-07-01 11:00,35.2,75
```

- Use 100 to 20,000 hourly samples from one sensor, at most 2 MB, with a comma header, decimal points, Celsius (−100 to 100) and relative humidity (0 to 100%). No empty measurements or embedded commas.
- Use increasing timestamps in a single time zone. The parser treats the displayed hour as the model clock. ISO `T`, optional `:00` seconds and a trailing `Z` are accepted. Whole-hour gaps reset recent history. Provide at least one pair of consecutive hourly readings.
- Supply a complete reference stream. Ten repeatable browser schedules mask refreshes. Each eligible row has a 24% chance of a brief miss. The bursty profile uses 17% after a success and 72% after a miss. Both profiles force a delivery on the first row and after each gap. The custom CSV generator is separate from the archived generator. Seed numbers identify runs within the selected dataset.
- The simulation measures disagreement with the reference stream under artificial misses. It cannot recover unrecorded measurements, validate sensor accuracy or evaluate actual network failures from this three-column file. An error-free replay has undefined recall.

## How Ensemble works

The [Python model](../research/verisense/ml/forecast_ranker.py) and [browser implementation](engine.js) combine Online ML with eight recursive least squares models. Each estimates temperature and humidity changes for a different delay from one to eight hours. They learn only from pairs of delivered readings. Features include recent movement, time of day, the last observed values and deviations from recent means. A forgetting factor of 0.997 discounts older training pairs.

A smooth threshold-crossing score uses past forecast residuals, combining a global scale with a three-hour time-of-day bucket. Its weight is `0.7 × min(1, observed pairs / 80)` for the relevant delay. Online ML supplies the remaining weight and handles outages longer than eight hours on its own. The scores rank checks. They have no probability calibration guarantee. A reading's detail panel shows the forecast, prior pair count and weights where available.

## Paired results

Each comparison uses **5%** of each window, rounded down, with identical tie keys. Each method spends **4,490 checks** per row of this table, pooled over ten schedules. Recall is the fraction of alert errors caught. The counts are occurrences across replays of the same 8,991 UCI readings.

| Misses | Window | Median wait | Errors | Online ML | Ensemble | Extra caught |
|---|---:|---:|---:|---:|---:|---:|
| Brief | 100 | 50 h | 1,013 | 802 (79.17%) | 835 (82.43%) | +33 |
| Bursty | 100 | 50 h | 2,592 | 1,203 (46.41%) | 1,244 (47.99%) | +41 |
| Brief | 500 | 259 h | 1,013 | 909 (89.73%) | 935 (92.30%) | +26 |
| Bursty | 500 | 259 h | 2,592 | 1,628 (62.81%) | 1,673 (64.54%) | +45 |

Increasing the window changes how checks are allocated and delays decisions. Compare models within a row. On brief misses with 100-row windows and a 20% budget, Ensemble lost one catch (1,010 versus 1,011). See [all paired counts](ensemble_reference.csv).

These estimates are exploratory. The pilot compared two feature variants and forecast weights of 0, 0.4, 0.7 and 1 using the first 5,400 rows of schedules 27001–27003. The table includes those rows. With the chosen settings held fixed, additional simulated schedules 29001–29010 at 5% and 100-row windows gave 743 versus 722 of 887 brief errors and 1,334 versus 1,291 of 2,739 bursty errors. These schedules reuse the same sensor history. The manuscript results are unchanged.

### Next validation

Log device sequence number, timestamp, temperature and humidity locally and independently log arrival time at the receiver. Join the logs to identify real missed deadlines. Reserve a later time period or another device before tuning. Test a time-limited verification queue with a fixed number of checks per hour. Compare recall, precision, checks per hour and the 95th percentile review delay on that reserved stream. The current CSV lab simulates losses and uses hourly features, so this field test requires a separate replay of actual delivery logs.

## How Online ML works

This experimental extension uses two online logistic regressions with AdaGrad updates. One learns changes in the heat flag (above 35 °C), the other learns changes in the humidity flag (at least 80%). Both start over for every replay. When an update arrives, each learner compares the new flag with earlier delivered flags 1, 2, 4, 8 and 12 hours back, where available. A missing update never provides a training target. Gaps clear the cache and the short history while preserving learned weights.

Features include distance to the actual alert boundary scaled by the square root of age, log age, alert state, signed recent movement, and cyclical time-of-day terms. The hourly scales of 1.6 °C and 5 relative humidity points are assumptions. The score p(heat change) + p(humidity change) - p(heat change) × p(humidity change) is a ranking heuristic. Its calibration and independence assumptions are unverified. Fresh outputs rank last because the simulation can only produce errors after a miss.

At the default window each method selects the same number of checks per closed 100-row batch, with shared tie keys. A 91-row tail gets four checks at 5%. The online model adapts to the local trace, while the original boosting model remains frozen. The comparison therefore includes the effect of adaptation. Only the offline audit uses the hidden source values.

## Earlier comparisons at the default 100-row window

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

From the repository root, run the following commands with Node.js and Python 3.12. The ensemble script needs NumPy as listed in `research/verisense/requirements-research.txt`.

```bash
node web/verify.cjs
python3 research/verisense/ml/online_sensor.py > /tmp/online.csv
diff -u web/online_reference.csv /tmp/online.csv
python3 research/verisense/ml/forecast_ranker.py > /tmp/ensemble.csv
diff -u web/ensemble_reference.csv /tmp/ensemble.csv
python3 research/verisense/ml/forecast_ranker.py --additional > /tmp/extra-ensemble.csv
```

The browser check verifies the 600 [original counts](../research/verisense/manuscript/evidence/uci_per_seed.csv), 100 [online counts](online_reference.csv) and 400 [paired counts](ensemble_reference.csv) against Python references. The latter include the previous 100 online results. It also checks CSV validation, quotas, hidden-value isolation and unchanged scores under truncation.

To repeat the earlier Online ML schedules 28001–28010 on Linux or WSL, [train a local Step 9 model](../research/verisense/docs/REPRODUCE.md) and run `python3 ml/online_comparison.py --run9 YOUR_STEP9_FOLDER > extra.csv` from `research/verisense`. The script uses the original six rankings and ties, then adds Online ML. Load only models trained locally.

The filtered temperature and relative humidity data in `data.js` are adapted from S. De Vito, [Air Quality](https://doi.org/10.24432/C59K5F), UCI Machine Learning Repository, 2008, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Refresh failures are simulated.
