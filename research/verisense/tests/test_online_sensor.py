"""Check the optional hourly ranker independently of the manuscript experiment."""
import csv
from datetime import datetime, timedelta
import unittest

from ml.online_sensor import OnlineSensor, WEB, alert, benchmark


class OnlineTests(unittest.TestCase):
    def test_thresholds_and_missing(self):
        self.assertEqual(alert(35, 80), 2)
        self.assertEqual(alert(35.1, 79.9), 1)
        model = OnlineSensor()
        start = datetime(2026, 1, 1)
        with self.assertRaises(ValueError):
            model.step(start, None)
        model.step(start, (35, 50))
        weights = model.heat.weights.copy()
        risk = model.step(start + timedelta(hours=1), None)
        self.assertTrue(0 <= risk <= 1)
        self.assertEqual(weights, model.heat.weights)
        model.step(start + timedelta(hours=2), (36, 49))
        self.assertNotEqual(weights, model.heat.weights)

    def test_reset_drops_old_pairs(self):
        model = OnlineSensor()
        start = datetime(2026, 1, 1)
        model.step(start, (35, 50))
        weights = model.heat.weights.copy()
        after = start + timedelta(hours=4)
        with self.assertRaises(ValueError):
            model.step(after, None)
        model.step(after, (38, 80))
        self.assertEqual(len(model.history), 1)
        self.assertEqual(weights, model.heat.weights)
        with self.assertRaises(ValueError):
            model.step(after, (36, 70))

    def test_reference(self):
        with (WEB / "online_reference.csv").open(newline="") as f:
            reader = csv.reader(f)
            next(reader)
            saved = list(reader)
        self.assertEqual(len(saved), 100)
        self.assertEqual(saved, [list(map(str, row)) for row in benchmark()])
