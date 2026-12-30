"""Acceptance layer. Never imports or sees the post-run grader, fault or outcome."""
from __future__ import annotations
import json
from my_first_check import sensor_ok
from .model import predict, train


def satisfies(domain, pair, value, learned=False):
    if type(value) is not int:
        return False
    a, b = pair
    if learned:
        if domain != "sensor":
            raise ValueError("the learned checker only supports sensors")
        return value == predict(train()["tree"], pair)
    if domain == "sensor":
        return sensor_ok(a, b, value)
    if domain == "orders":
        if a < 5:
            return value == a*b
        # This inequality characterizes the rounded-down discounted amount.
        return 10*value <= 9*a*b < 10*(value + 1)
    if domain == "stock":
        return value == 0 if b <= a else value > 0 and a + value == b
    raise ValueError("unknown rule")


def inspect_files(out, domain, pairs, learned=False):
    """Require every index exactly once and check every stored value.

    Returning the number examined makes the cost of the extra guard visible.
    """
    bad, evaluated = [], 0
    if set(p.name for p in out.iterdir()) != {f"part-{j}.jsonl" for j in range(4)}:
        return False, [], 0
    try:
        for j in range(4):
            path = out / f"part-{j}.jsonl"
            if path.is_symlink() or not path.is_file():
                return False, [], evaluated
            indices = range(j, len(pairs), 4)
            lines = path.read_text(encoding="utf8").splitlines()
            if len(lines) != len(indices):
                return False, [], evaluated
            for expected_index, line in zip(indices, lines):
                record = json.loads(line)
                if (type(record) is not list or len(record) != 2 or
                        type(record[0]) is not int or record[0] != expected_index):
                    return False, [], evaluated
                evaluated += 1
                if not satisfies(domain, pairs[expected_index], record[1], learned):
                    bad.append(expected_index)
    except (OSError, ValueError, RecursionError):
        return False, [], evaluated
    return not bad, sorted(bad), evaluated
