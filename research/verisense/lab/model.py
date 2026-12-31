"""Small CART-style classifier trained on synthetic sensor pairs, standard library only.

The training set is a separate sample from the specified rule. This is an educational
model of a known mapping. The held-out grid score is not a measure of real IoT accuracy.
"""
from __future__ import annotations
from collections import Counter
from functools import lru_cache
from random import Random


def _cost(samples):
    counts = Counter(p[2] for p in samples)
    return len(samples) - sum(v*v for v in counts.values())/len(samples)


def fit(samples, depth=0):
    counts = Counter(p[2] for p in samples)
    if len(counts) == 1 or depth == 4:
        return counts.most_common(1)[0][0]
    best = _cost(samples)
    split = None
    for feature in (0, 1):
        for cut in sorted({s[feature] for s in samples})[:-1]:
            left = [s for s in samples if s[feature] <= cut]
            right = [s for s in samples if s[feature] > cut]
            loss = _cost(left) + _cost(right)
            if loss < best:
                best, split = loss, (feature, cut, left, right)
    if split is None:
        return counts.most_common(1)[0][0]
    feature, cut, left, right = split
    return (feature, cut, fit(left, depth+1), fit(right, depth+1))


def predict(tree, pair):
    while not isinstance(tree, int):
        feature, cut, left, right = tree
        tree = left if pair[feature] <= cut else right
    return tree


@lru_cache(maxsize=1)
def train():
    # Shuffling uses a dedicated seed, independent of any evaluation condition.
    grid = [(a, b, (0 if a <= 35 else 1) + (0 if b < 80 else 2))
            for a in range(18, 47) for b in range(30, 100)]
    Random(2027).shuffle(grid)
    fit_rows, unseen = grid[:400], grid[400:]
    tree = fit(fit_rows)
    hits = sum(predict(tree, (a, b)) == y for a, b, y in unseen)
    return {"tree": tree, "train_count": len(fit_rows),
            "test_count": len(unseen), "correct": hits, "seed": 2027}
