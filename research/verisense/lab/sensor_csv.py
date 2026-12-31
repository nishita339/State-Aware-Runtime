"""Read a local sensor CSV. Keep raw files separate from the synthetic benchmark."""
import csv
from dataclasses import dataclass
from math import isfinite
from benchmarks.workflows import Case


@dataclass(frozen=True)
class SensorCase(Case):
    rows: tuple

    def inputs(self):
        return self.rows


def load_csv(path, fault):
    rows = []
    with path.open(newline="", encoding="utf-8-sig") as f:
        reader = csv.reader(f, strict=True)
        header = [name.lower().strip() for name in next(reader, [])]
        if header.count("temperature") != 1 or header.count("humidity") != 1:
            raise ValueError("Use one temperature and one humidity column. See sample_sensor.csv.")
        ti, hi = header.index("temperature"), header.index("humidity")
        for row in reader:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f"CSV line {reader.line_num} has the wrong number of columns.")
            try:
                t, h = float(row[ti]), float(row[hi])
            except ValueError as exc:
                raise ValueError(f"CSV line {reader.line_num} needs numeric readings.") from exc
            if not isfinite(t) or not isfinite(h) or not 0 <= h <= 100:
                raise ValueError(f"Check CSV line {reader.line_num}. Use finite temperature and 0-100 humidity.")
            rows.append((t, h))
            if len(rows) > 100:
                raise ValueError("For this demo use a CSV with 6 to 100 readings.")
    if len(rows) < 6:
        raise ValueError("For this demo use a CSV with 6 to 100 readings.")
    return SensorCase("sensor", len(rows), 0, fault, tuple(rows))

