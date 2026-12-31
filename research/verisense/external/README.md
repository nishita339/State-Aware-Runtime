# VeriSense AI · UCI Air Quality evaluation and CPU measurements

[Study overview](../README.md) · [Evidence](../manuscript/evidence/uci_summary.csv)

The ten-page manuscript reports this exploratory follow-up in Section 10. The review budget, six rankings, synthetic model and alert logic stay unchanged. No tuning on UCI. Source readings are real, refresh failures simulated.

## Reproduction

From the research directory with the research dependencies installed, run `python ml/external_step27.py --run9 YOUR_OWN_RUN_ID` after building Step 9. Use only a trusted, locally trained run. The first invocation downloads a checksummed ZIP. Each run writes fresh evidence to runs/step27-*. The reference folder contains a separate reference run. The optional local folder records hardware-dependent results.

## Trace and experimental unit

S. De Vito, [Air Quality](https://doi.org/10.24432/C59K5F), UCI Machine Learning Repository, 2008, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See also De Vito et al., “On field calibration of an electronic nose for benzene estimation in an urban pollution monitoring scenario”, Sensors and Actuators B, 129 (2008). We used temperature and relative humidity only. No pollution predictions were evaluated.

The CSV provides 8,991 usable hourly observations across 17 continuous segments after removing invalid timestamps, duplicate times, missing temperature or RH (including -200), and RH outside 0–100%. No interpolation. Logged dates span 10 March 2004 through 4 April 2005. The cache resets at breaks. Failure probabilities are per observation, so outage durations differ from the Intel study. This is a transfer check across datasets, not a controlled estimate of a site effect.

## Coverage at 1%

The same 8,991 observations receive ten schedules for each profile. Each schedule checks 89 outputs. A final batch of 91 gets zero checks at 1%. Each profile has 890 pooled checks.

| Profile | Error occurrences | Threshold | ML | Hybrid |
|---|---:|---:|---:|---:|
| Brief | 1,013 | 211 (20.83%) | 190 (18.76%) | 207 (20.43%) |
| Bursty | 2,592 | 194 (7.48%) | 207 (7.99%) | 207 (7.99%) |

Even perfect prioritization cannot exceed 890 / 2,592 = 34.34% pooled bursty recall before accounting for batch constraints. The 1% hybrid and ML counts tie under bursty failures. This does not imply that they selected identical rows. Inspect [all budgets](reference/summary.csv) and [seed counts](reference/per_seed.csv). Scores measure error detection, not repairs.

## Profiling protocol

An extra bursty schedule (27999) uses three warm-up calls. Full-trace history construction is measured ten times. For the 89 complete batches of 100 we time threshold ranking, feature margins plus model inference and ranking, and rank fusion separately. Each batch ranking is compared with its offline counterpart. Local grading recomputes the alert for the top 1 or 20 hybrid selections on arrays in RAM. Input loading, batch waiting, network, database, durable recovery and LLM latency are excluded. Small timing differences may reflect call overhead.

Wall time uses perf_counter_ns and CPU time uses process_time_ns. Report median and 95th percentile elapsed milliseconds plus median CPU milliseconds. Peak RSS is the Linux high-water mark for the whole Python process including model, dataset and evaluation. It is not the incremental memory of a single policy. Timing results are descriptive, vary by hardware and should not be added across percentiles.
