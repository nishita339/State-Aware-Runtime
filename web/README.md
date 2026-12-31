# VeriSense AI · Browser simulator

Open [index.html](index.html) from a downloaded checkout. GitHub displays the source when you click the file online. Keep the directory structure intact so that the paper and recovery lab open locally.

1. Select **Run model**, **Brief misses**, schedule **27001** and **5%**.
2. Select **ML model**. Of 105 errors, 69 are caught and 36 are missed. The 449 checks include correct outputs.
3. Select **Threshold**. It catches 74 errors with the same budget. Inspect **Missed errors** and export the filtered rows to CSV.
4. Select **Study results** for pooled counts across ten schedules on each trace.

[engine.js](engine.js) computes 16 features from visible history, scores the exported trees and ranks each completed batch. [data.js](data.js) contains the tree parameters, filtered UCI readings, simulated schedules and aggregate study results. Intel Lab is available as saved results only.

Run `node web/verify.cjs` from the repository root to compare all 600 UCI rows against the [Python reference](../research/verisense/manuscript/evidence/uci_per_seed.csv). No npm installation is required.

Data adapted from S. De Vito, [Air Quality](https://doi.org/10.24432/C59K5F), UCI Machine Learning Repository, 2008, [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). We filtered temperature and relative humidity and simulated missed refreshes. See the [protocol](../research/verisense/external/README.md).
