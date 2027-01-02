"""Compare the online ranker with all original rankers on additional UCI schedules.

Run from research/verisense after training your own Step 9 model:
    python ml/online_comparison.py --run9 run-YOUR_ID
The UCI trace is the same as the one shipped in the browser simulator.
"""
import argparse
import csv
import sys

import external_step27 as external
import numpy as np
import pandas as pd

from online_sensor import BUDGETS, load_replay, ranks


def compare(run_id):
    model, _ = external.v.a.read_model(run_id)
    rows = load_replay()["rows"]
    frame = pd.DataFrame(rows, columns=["timestamp", "temp", "rh"])
    t, h = frame.temp.to_numpy(), frame.rh.to_numpy()
    first = pd.to_datetime(frame.timestamp).diff().ne(pd.Timedelta(hours=1)).to_numpy()
    n = len(rows)
    for seed in range(28001, 28011):
        u = np.random.default_rng(seed).random(n)
        tie = np.random.default_rng(seed + 100000).permutation(n)
        for profile in ("brief", "bursty"):
            src = external.s.cache(first, u, profile)
            features = external.v.visible(t, h, first, src)
            orders = external.ranks(model, features, tie)
            orders["online"] = np.array(ranks(rows, src, tie))
            truth = external.s.alerts(t, h)
            wrong = truth[src] != truth
            for budget in BUDGETS:
                for name, order in orders.items():
                    selected = external.quota(order, budget)
                    yield (profile, seed, budget, name, int(selected.sum()),
                           int(wrong.sum()), int(wrong[selected].sum()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run9", required=True, help="Locally trained Step 9 run directory name")
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("profile", "seed", "budget", "method", "checks", "errors", "caught"))
    writer.writerows(compare(parser.parse_args().run9))
