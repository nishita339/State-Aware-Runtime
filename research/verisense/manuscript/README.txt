VeriSense AI | Manuscript and analysis evidence
Upload the ZIP as a new Overleaf project. Select main.tex and pdfLaTeX. Compile twice locally for citations.
The manuscript uses a general article layout. Confirm authorship, affiliation, target venue and AI disclosure before submission.

Evidence from reference runs with aggregate counts matching the supplied terminal reports
Synthetic study: protocol.txt, metrics.csv, window_hits.csv, summary.json, paired.csv
Sensor study: cleaning.csv, splits.csv, protocol.json, temporal_report.txt, temporal_paired.csv, per_seed.csv, primary.csv, all_budgets.csv, paired_bootstrap.csv
The reference runs have their own identifiers. These are not copies of the author's local results.
Use python verify.py with NumPy to check aggregate consistency and recompute the four schedule bootstrap comparisons.
This is an editing and results archive. It excludes raw sensor data, models and the full experimental environment.

Version 3 (31 December 2026). UCI counts are reference records that the author's Step 27 run matched row by row. Timings are transcribed from the author's step27-t6g2yuyr terminal output, rounded to five decimal places in milliseconds. Peak process RSS was 160.4 MiB. The ZIP contains summary timings only. The machine-specific raw timings remain in the local run folder.
