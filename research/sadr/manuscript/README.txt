SADR | Manuscript and analysis evidence
Upload the ZIP as a new Overleaf project. Select main.tex and pdfLaTeX. Compile twice locally for citations.
The manuscript uses a general article layout. Confirm authorship, affiliation, target venue and AI disclosure before submission.

Evidence from reference runs with aggregate counts matching the supplied terminal reports
Synthetic study: protocol.txt, metrics.csv, window_hits.csv, summary.json, paired.csv
Sensor study: cleaning.csv, splits.csv, protocol.json, temporal_report.txt, temporal_paired.csv, per_seed.csv, primary.csv, all_budgets.csv, paired_bootstrap.csv
The reference runs have their own identifiers. These are not copies of the author's local results.
Use python verify.py with NumPy to check aggregate consistency and recompute the four schedule bootstrap comparisons.
This is an editing and results archive. It excludes raw sensor data, models and the full experimental environment.
