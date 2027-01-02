"""Experimental hourly ensemble. Run this file to reproduce browser replay counts.

The default output uses the ten archived UCI schedules. --additional creates a
separate comparison on ten other schedules. No model file or network is needed.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timedelta
import math
import sys

import numpy as np

if __package__:
    from .online_sensor import OnlineSensor, BUDGETS, alert, load_replay
else:
    from online_sensor import OnlineSensor, BUDGETS, alert, load_replay


class Horizon:
    """Recursive least squares for temperature and RH changes at a fixed lag."""

    def __init__(self, lag):
        self.P = np.eye(17) / 8
        self.W = np.zeros((2, 17))
        self.var = np.array([1.6 ** 2, 5.0 ** 2]) * lag
        self.local = np.tile(self.var, (8, 1))
        self.count = 0

    def update(self, past, a, b, hour):
        x, temp, rh = past
        error = np.array([a - temp, b - rh]) - self.W @ x
        px = self.P @ x
        den = .997 + x @ px
        self.W += np.outer(error, px) / den
        self.P = (self.P - np.outer(px, px) / den) / .997
        self.var += .02 * (np.minimum(9 * self.var, error ** 2) - self.var)
        local = self.local[hour // 3]
        local += .08 * (np.minimum(9 * self.var, error ** 2) - local)
        self.count += 1

    def score(self, past, hour):
        x, temp, rh = past
        dt, dh = self.W @ x
        vt, vh = .3 * self.var + .7 * self.local[hour // 3]

        def flip(distance, active, scale):
            z = 1.7 * distance * (-1 if active else 1) / scale
            return 1 / (1 + math.exp(max(-40, min(40, z))))

        heat = flip(35 - temp - dt, temp > 35, max(.2, math.sqrt(vt)))
        humid = flip(80 - rh - dh, rh >= 80, max(.5, math.sqrt(vh)))
        return heat + humid - heat * humid


class Ensemble:
    """One instance per hourly stream. Pass None for every simulated miss."""

    def __init__(self):
        self.online = OnlineSensor()
        self.models = {i: Horizon(i) for i in range(1, 9)}
        self.history = {}

    def step(self, ts, delivered):
        previous = self.online.last_tick
        baseline = self.online.step(ts, delivered)
        i = self.online.tick
        if previous is None or ts - previous != timedelta(hours=1):
            self.history.clear()
        self.history.pop(i - 25, None)
        if delivered is None:
            age = int((ts - self.online.latest.time) / timedelta(hours=1))
            if age > 8:
                return baseline, baseline
            model = self.models[age]
            weight = .7 * min(1, model.count / 80)
            score = model.score(self.history[i - age], ts.hour)
            return baseline, (1 - weight) * baseline + weight * score

        a, b = delivered
        for lag, model in self.models.items():
            if i - lag in self.history:
                model.update(self.history[i - lag], a, b, ts.hour)
        recent = self.history.values()
        at = sum(p[1] for p in recent) / len(recent) if recent else a
        ah = sum(p[2] for p in recent) / len(recent) if recent else b
        phase = ts.hour * math.pi / 12
        sin, cos = math.sin(phase), math.cos(phase)
        s2, c2 = math.sin(2 * phase), math.cos(2 * phase)
        t, h, mean = (a - 18) / 12, (b - 50) / 25, (at - 18) / 12
        obs = self.online.latest
        x = np.array([1, sin, cos, s2, c2, t, h, math.tanh(obs.dt / 2),
                      math.tanh(obs.dh / 6), t * sin, t * cos, h * sin, h * cos,
                      math.tanh((a - at) / 6), math.tanh((b - ah) / 20), mean * c2, mean * s2])
        self.history[i] = (x, a, b)
        return baseline, baseline


def replay(rows, sources):
    model = Ensemble()
    result = []
    last = None
    for i, ((stamp, a, b), src) in enumerate(zip(rows, sources, strict=True)):
        if src == i:
            last = i
        if src != last:
            raise ValueError("Source does not point to the latest delivered reading")
        result.append(model.step(datetime.fromisoformat(stamp), (a, b) if i == src else None))
    return np.array(result).T


def order_counts(scores, ties, truth, sources, width):
    index = np.arange(len(truth))
    order = np.lexsort((ties, -scores, index // width))
    wrong = truth[sources] != truth
    size = np.minimum(width, len(index) - (index // width) * width)
    for budget in BUDGETS:
        selected = order[index % width < size * budget // 100]
        yield budget, len(selected), int(wrong.sum()), int(wrong[selected].sum())


def benchmark(additional=False):
    data = load_replay()
    rows = data["rows"]
    times = [datetime.fromisoformat(row[0]) for row in rows]
    first = [True] + [b - a != timedelta(hours=1) for a, b in zip(times, times[1:])]
    for profile in ("brief", "bursty"):
        for offset, schedule in enumerate(data["schedules"]):
            seed = (29001 if additional else 27001) + offset
            if additional:
                ties = np.random.default_rng(seed + 100000).permutation(len(rows))
                draws = np.random.default_rng(seed).random(len(rows))
                sources, missed = [], False
                for i, reset in enumerate(first):
                    rate = .24 if profile == "brief" else (.72 if missed else .17)
                    missed = not reset and draws[i] < rate
                    sources.append(sources[-1] if missed else i)
            else:
                ties, sources = schedule["tie"], schedule[profile]
            online, ensemble = replay(rows, sources)
            truth = np.array([alert(a, b) for _, a, b in rows])
            for width in (100, 500):
                for name, scores in (("online", online), ("ensemble", ensemble)):
                    for b, checks, errors, caught in order_counts(scores, ties, truth, sources, width):
                        yield profile, seed, width, b, name, checks, errors, caught


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--additional", action="store_true")
    args = parser.parse_args()
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("profile", "seed", "window", "budget", "method", "checks", "errors", "caught"))
    writer.writerows(benchmark(args.additional))
