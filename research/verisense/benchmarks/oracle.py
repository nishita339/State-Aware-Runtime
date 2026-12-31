"""Independent final-state grader. No access to fault labels, policy, or receipts."""
import json
from pathlib import Path


def correct(directory: Path, domain: str, inputs: tuple[tuple[int, int], ...]) -> bool:
    expected = {f"part-{s}.jsonl": [] for s in range(4)}
    for i, (a, b) in enumerate(inputs):
        if domain == "sensor":      # degrees C and relative humidity
            value = 0
            if a > 35:
                value += 1
            if b >= 80:
                value += 2
        elif domain == "orders":    # units and unit price, 10% discount on >= 5 units
            gross = a * b
            value = gross if a < 5 else gross - (gross + 9) // 10
        elif domain == "stock":     # on hand and requested
            value = b - a if b > a else 0
        else:
            raise ValueError(domain)
        expected[f"part-{i % 4}.jsonl"].append([i, value])
    if {f.name for f in directory.iterdir()} != set(expected):
        return False
    for name, target in expected.items():
        file = directory / name
        if file.is_symlink() or not file.is_file():
            return False
        try:
            actual = [json.loads(s) for s in file.read_text(encoding="utf-8").splitlines()]
        except (ValueError, OSError, RecursionError):
            return False
        if actual != target or any(type(x) is not int for pair in actual for x in pair):
            return False
    return True
