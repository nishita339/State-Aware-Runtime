"""Regression tests for the hourly forecast extension and batch allocator."""
import csv
from datetime import datetime, timedelta
import unittest

import numpy as np

from ml.forecast_ranker import Ensemble, order_counts, replay
from ml.online_sensor import WEB, alert, load_replay


class ForecastTests(unittest.TestCase):
    def test_fallback_and_missing_targets(self):
        model = Ensemble()
        start = datetime(2026, 1, 1)
        hour = timedelta(hours=1)
        model.step(start, (32, 70))
        online, score = model.step(start + hour, None)
        self.assertEqual(online, score)
        for t in range(2, 105):
            model.step(start + hour * t, (32 + t % 7, 65 + t % 19))
        counts = [m.count for m in model.models.values()]
        self.assertEqual(counts[0], 102)
        for gap in range(1, 10):
            online, score = model.step(start + hour * (104 + gap), None)
            self.assertTrue(0 <= score <= 1)
            if gap == 1:
                self.assertNotAlmostEqual(score, online)
        self.assertEqual(online, score)
        self.assertEqual(counts, [m.count for m in model.models.values()])
        with self.assertRaises(ValueError):
            model.step(start + hour * 120, None)
        model.step(start + hour * 120, (33, 70))
        self.assertEqual(len(model.history), 1)
        self.assertEqual(counts, [m.count for m in model.models.values()])

    def test_hidden_readings_and_future_do_not_affect_scores(self):
        data = load_replay()
        rows = data["rows"][:400]
        sources = data["schedules"][0]["bursty"][:400]
        hidden = [(ts, 46, 99) if i != sources[i] else (ts, a, b)
                  for i, (ts, a, b) in enumerate(rows)]
        expected = replay(rows, sources)
        np.testing.assert_array_equal(expected, replay(hidden, sources))
        np.testing.assert_array_equal(expected[:, :211], replay(rows[:211], sources[:211]))
        with self.assertRaises(ValueError):
            replay(rows[:3], [0, 1, 0])

    def test_reference_and_partial_window(self):
        data = load_replay()
        rows = data["rows"]
        schedule = data["schedules"][0]
        sources = schedule["brief"]
        online, ensemble = replay(rows, sources)
        truth = np.array([alert(a, b) for _, a, b in rows])
        actual = []
        for width in (100, 500):
            for method, scores in (("online", online), ("ensemble", ensemble)):
                for b, checks, errors, hits in order_counts(scores, schedule["tie"], truth, sources, width):
                    self.assertEqual(checks, len(rows) * b // 100)
                    actual.append([str(width), str(b), method, str(checks), str(errors), str(hits)])
        with (WEB / "ensemble_reference.csv").open(newline="") as f:
            saved = [r[2:] for r in csv.reader(f) if r[:2] == ["brief", "27001"]]
        self.assertEqual(saved, actual)
