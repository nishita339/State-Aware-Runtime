"""Experimental crossing-risk model for an hourly sensor. No third-party packages.

Run python research/verisense/ml/online_sensor.py from a checkout. This prints
per-schedule counts for the same UCI replays as the browser. Only the offline
grader sees the hidden readings. Original manuscript code and outputs stay fixed.
"""
from __future__ import annotations

import csv
import json
import math
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

WEB = Path(__file__).resolve().parents[3] / "web"
BUDGETS = (1, 2, 5, 10, 20)


def alert(temp: float, rh: float) -> int:
    return int(temp > 35) + 2 * int(rh >= 80)


@dataclass(frozen=True)
class Observation:
    time: datetime
    temp: float
    rh: float
    code: int
    dt: float
    dh: float


class Crossing:
    """Binary logistic regression with an AdaGrad step after each observed pair."""

    def __init__(self, bit: int, boundary: float, scale: float):
        self.bit = bit
        self.boundary = boundary
        self.scale = scale
        self.weights = [-0.3, -1.8, 0, 0.5, 0.35, 0, 0, 0, 0]
        self.squares = [1.0] * len(self.weights)

    def estimate(self, start: Observation, end_hour: int, age: int, target: int | None = None) -> float:
        active = int(bool(start.code & self.bit))
        direction = 1 - 2 * active
        value, speed = (start.temp, start.dt) if self.bit == 1 else (start.rh, start.dh)
        distance = abs(value - self.boundary) / (self.scale * math.sqrt(age))
        rad = math.pi / 12
        mid = (end_hour - age / 2) * rad
        x = (1, min(distance, 9), math.log(age), active,
             direction * math.tanh(speed / self.scale),
             direction * math.cos(mid), direction * math.sin(mid),
             math.cos(end_hour * rad), math.sin(end_hour * rad))
        z = sum(v * w for v, w in zip(x, self.weights))
        p = 1 / (1 + math.exp(-max(-500, min(z, 500))))
        if target is not None:
            y = int(bool((target ^ start.code) & self.bit))
            for i, value in enumerate(x):
                gradient = (y - p) * value
                self.squares[i] += gradient ** 2
                self.weights[i] += 0.14 * gradient / math.sqrt(self.squares[i])
        return p


class OnlineSensor:
    """Use one instance per sensor. A gap must start with a new observation."""

    def __init__(self):
        self.heat = Crossing(1, 35, 1.6)
        self.humidity = Crossing(2, 80, 5)
        self.history: dict[int, Observation] = {}
        self.last_tick: datetime | None = None
        self.latest: Observation | None = None
        self.tick = 0

    def step(self, time: datetime, delivered: tuple[float, float] | None) -> float:
        """Return a ranking score. Pass None when this hour's update is missing."""
        if self.last_tick is not None and time <= self.last_tick:
            raise ValueError("Timestamps must increase")
        reset = self.last_tick is None or time - self.last_tick != timedelta(hours=1)
        if reset and delivered is None:
            raise ValueError("An initial or post-gap reading is required")
        if delivered is not None:
            temp, rh = delivered
            if not math.isfinite(temp) or temp == -200 or not 0 <= rh <= 100:
                raise ValueError("Invalid sensor value")
        if reset:
            self.history.clear()
            self.latest = None
        self.tick += 1
        self.last_tick = time
        self.history.pop(self.tick - 13, None)
        old = self.latest
        if delivered is None:
            age = int((time - old.time) / timedelta(hours=1))
            heat = self.heat.estimate(old, time.hour, age)
            humidity = self.humidity.estimate(old, time.hour, age)
            return heat + humidity - heat * humidity
        code = alert(temp, rh)
        for lag in (1, 2, 4, 8, 12):
            past = self.history.get(self.tick - lag)
            if past is not None:
                self.heat.estimate(past, time.hour, lag, code)
                self.humidity.estimate(past, time.hour, lag, code)
        dt = dh = 0.0
        if old:
            elapsed = (time - old.time) / timedelta(hours=1)
            dt = (temp - old.temp) / elapsed
            dh = (rh - old.rh) / elapsed
        self.latest = Observation(time, temp, rh, code, dt, dh)
        self.history[self.tick] = self.latest
        return -math.inf  # Fresh rows sort last, including when stale scores underflow.


def load_replay():
    raw = (WEB / "data.js").read_text(encoding="utf-8").strip()
    return json.loads(raw.removeprefix("const data=").removesuffix(";"))


def ranks(rows, sources, ties):
    """Use delivered observations only. Freeze batch ranks before scoring outcomes."""
    model = OnlineSensor()
    scores = []
    last = None
    for i, ((ts, temp, rh), source) in enumerate(zip(rows, sources, strict=True)):
        if i == source:
            last = i
        if source != last:
            raise ValueError("Expected the latest delivered reading")
        scores.append(model.step(datetime.fromisoformat(ts), (temp, rh) if source == i else None))
    order = [0] * len(rows)
    for start in range(0, len(rows), 100):
        indices = range(start, min(len(rows), start + 100))
        for rank, i in enumerate(sorted(indices, key=lambda k: (-scores[k], ties[k]))):
            order[i] = rank
    return order


def benchmark():
    data = load_replay()
    rows = data["rows"]
    for profile in ("brief", "bursty"):
        for seed, schedule in enumerate(data["schedules"], 27001):
            sources = schedule[profile]
            order = ranks(rows, sources, schedule["tie"])
            truth = [alert(temp, rh) for _, temp, rh in rows]
            wrong = [truth[i] != truth[j] for i, j in enumerate(sources)]
            for budget in BUDGETS:
                selected = [i for i, rank in enumerate(order)
                            if rank < min(100, len(rows) - i // 100 * 100) * budget // 100]
                yield profile, seed, budget, "online", len(selected), sum(wrong), sum(wrong[i] for i in selected)


if __name__ == "__main__":
    writer = csv.writer(sys.stdout, lineterminator="\n")
    writer.writerow(("profile", "seed", "budget", "method", "checks", "errors", "caught"))
    writer.writerows(benchmark())
