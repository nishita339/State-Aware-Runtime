"""VeriSense AI / Step 7. Build a grouped, synthetic dataset for ranking extra checks.

Run from VeriSense-Recovery: python ml/build_features.py
Target: was a newly emitted value wrong for the source at that tick?
No LLM, internet, GPU, or third-party training library is needed here.
"""
from __future__ import annotations

import csv
import json
import logging
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent.parent
if not (ROOT / "lab/run.py").is_file():
    raise SystemExit("Save this file as VeriSense-Recovery/ml/build_features.py")
sys.path[:0] = [str(ROOT), str(ROOT / "src")]

from benchmarks.workflows import Case
from lab.guard import satisfies
from lab.run import variant

STEPS = 50
DOMAINS = ("sensor", "orders", "stock")
SPLITS = ("train", "validation", "test")
# The first number is the probability of a missed refresh after a success.
# The second is the probability of another missed refresh after a miss.
PROFILES = {"brief": (0.24, 0.24), "bursty": (0.17, 0.72)}
SEED = 7229
OUT = ROOT / "ml" / "step7_v1"

# Only these numeric columns may be passed to a model.
FEATURES = {
    "is_sensor": "Sensor alert task",
    "is_orders": "Order total task",
    "is_stock": "Stock shortfall task",
    "cache_age": "Ticks since the last successful refresh, from its timestamp",
    "seen_a": "Visible temperature, order quantity, or stock on hand",
    "seen_b": "Visible humidity, unit price in cents, or requested units",
    "candidate": "Tool value available before optional checking",
    "last_jump_a": "Absolute change between the last two received A values",
    "last_jump_b": "Absolute change between the last two received B values",
    "misses_last5": "Number of missed refreshes in this and the previous four ticks",
    "changes_last5": "Number of observed pair changes over that same window",
    "outputs_changed_last5": "Number of candidate changes over that same window",
}


@dataclass(frozen=True)
class VisibleCase(Case):
    """The VeriSense AI tool only gets what the cache has delivered."""
    samples: tuple

    def inputs(self):
        return self.samples


def stream(domain, group):
    """One evolving synthetic source. The source is hidden from the risk features."""
    rng = Random(f"{SEED}/source/{group}")
    # For orders, an event is a revision of one shopping cart.
    limits = {"sensor": ((20, 45, 2), (40, 99, 5)),
              "orders": ((1, 12, 1), (100, 5000, 25)),
              "stock": ((0, 35, 3), (1, 35, 3))}[domain]
    pair = [rng.randint(lo, hi) for lo, hi, _ in limits]
    change_rate = rng.choice((0.2, 0.45, 0.8))
    for t in range(STEPS):
        if t:
            for j, (lo, hi, step) in enumerate(limits):
                if rng.random() < change_rate:
                    shift = rng.choice((-1, 1)) * rng.randint(1, step)
                    pair[j] = max(lo, min(hi, pair[j] + shift))
        yield tuple(pair)


def observe(source, group, profile):
    """Simulate a timestamped last-known-value cache. Tick zero is always fresh."""
    rng = Random(f"{SEED}/delivery/{group}/{profile}")
    p_start, p_continue = PROFILES[profile]
    age = 0
    for t, current in enumerate(source):
        if t and rng.random() < (p_continue if age else p_start):
            age += 1
        else:
            age = 0
            visible = current
        yield visible, age


def encode_history(domain, delivered, candidates):
    """Causal, one-pass reconstruction. No truth, split, profile or fault label here."""
    previous = previous_output = None
    jump_a = jump_b = 0
    history = []
    for (pair, age), output in zip(delivered, candidates, strict=True):
        if previous is not None and age == 0:
            jump_a, jump_b = (abs(x-y) for x, y in zip(pair, previous))
        history.append((int(age > 0), int(previous is not None and previous != pair),
                        int(previous_output is not None and previous_output != output)))
        history = history[-5:]
        window = [sum(column) for column in zip(*history)]
        row = [int(domain == name) for name in DOMAINS]
        row += [age, *pair, output, jump_a, jump_b, *window]
        if len(row) != len(FEATURES) or any(type(v) is not int for v in row):
            raise ValueError("Invalid feature schema")
        yield row
        previous, previous_output = pair, output


def execute(domain, index, group, source, profile):
    delivered = tuple(observe(source, group, profile))
    seen = tuple(pair for pair, _ in delivered)
    # No additional pilot fault injection. Only cache delivery varies.
    case = VisibleCase(domain, STEPS, 1000 + index, "clean", seen)
    with TemporaryDirectory(prefix="verisense7-") as temp:
        run = variant(case, "full", Path(temp))
    # The existing lab grader checks correctness for the *visible* inputs.
    # Its verdict is a harness sanity check, never an ML input or our target.
    if not run["valid"] or run["actions"] != STEPS:
        raise RuntimeError(f"Invalid runtime execution for {group}/{profile}")
    candidates = run["produced"]  # first emission, before optional verification
    X = list(encode_history(domain, delivered, candidates))
    # Changing the future must not change earlier feature rows.
    n = STEPS // 2
    if X[:n] != list(encode_history(domain, delivered[:n], candidates[:n])):
        raise ValueError("Prefix consistency check failed")
    # Attach labels only after X is computed. Compare against the CURRENT source.
    y = [int(not satisfies(domain, pair, value))
         for pair, value in zip(source, candidates, strict=True)]
    if any(target and age == 0 for target, (_, age) in zip(y, delivered)):
        raise ValueError("Unexpected error on a fresh read")
    return X, y


def groups():
    # Split before generating labels. Keep both profiles of each task together.
    for domain in DOMAINS:
        ids = list(range(100))
        Random(f"{SEED}/split/{domain}").shuffle(ids)
        for position, i in enumerate(ids):
            split = "train" if position < 70 else "validation" if position < 85 else "test"
            yield domain, i, f"{domain}-{i:03d}", split


def write_table(path, columns, rows):
    with path.open("x", encoding="utf-8", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(columns)
        writer.writerows(rows)


def build(dest):
    batches = {s: [] for s in SPLITS}
    group_sets = {s: set() for s in SPLITS}
    unique_sequences = set()
    example = []
    shown = Counter()
    stats = Counter()
    for number, (domain, i, group, split) in enumerate(groups(), 1):
        source = tuple(stream(domain, group))
        if (domain, source) in unique_sequences:
            raise ValueError("Repeated base workflow")
        unique_sequences.add((domain, source))
        group_sets[split].add(group)
        for profile in PROFILES:
            X, y = execute(domain, i, group, source, profile)
            if len(X) != STEPS or len(y) != STEPS:
                raise ValueError("Incomplete trace")
            for t, (row, target) in enumerate(zip(X, y, strict=True)):
                key = (group, profile, t)
                batches[split].append((key, row, target))
                if split == "train":
                    stats["positive"] += target
                    stats["stale"] += int(row[3] > 0)
                    # Teaching examples only, deliberately balanced for inspection.
                    if row[3] > 0 and shown[domain, target] < 2:
                        shown[domain, target] += 1
                        example.append([*key, *row[3:7], *source[t], target])
        if number % 50 == 0:
            print(f"  {number}/300 base workflows completed", flush=True)

    if sum(map(len, group_sets.values())) != len(set.union(*group_sets.values())):
        raise ValueError("Group leakage across splits")
    if not 0 < stats["positive"] < stats["stale"]:
        raise ValueError("Need correct and incorrect stale examples in training")

    counts = {}
    for split, n in zip(SPLITS, (210, 45, 45)):
        batch = batches[split]
        if (len(group_sets[split]) != n or len(batch) != n*2*STEPS or
                len({key for key, _, _ in batch}) != len(batch)):
            raise ValueError(f"Check split {split}")
        keys, X, y = zip(*batch)
        counts[split] = {"workflows": n, "rows": len(batch)}
        write_table(dest/f"X_{split}.csv", FEATURES, X)
        write_table(dest/f"y_{split}.csv", ["initial_error"], ([v] for v in y))
        write_table(dest/f"groups_{split}.csv", ["workflow_id", "profile", "event"], keys)
    write_table(dest/"audit_train_only.csv", [
        "workflow_id", "profile", "event", "cache_age", "seen_a", "seen_b", "candidate",
        "truth_a", "truth_b", "initial_error"], example)

    info = dict(version=1, seed=SEED, events_per_run=STEPS, delivery_profiles=PROFILES,
                features=FEATURES, target="initial_error = 1 if first emission disagrees with current source",
                counts=counts, training_errors=stats["positive"], stale_training_rows=stats["stale"],
                data="Synthetic, scripted VeriSense AI runs. No live models or field error rates.",
                use=["Match X, y and groups by row order. Never sort separately.",
                     "Fit only X_train and y_train. The audit table contains truth. Exclude it.",
                     "Keep workflow_id groups together in development folds.",
                     "Audit rows are deliberately selected by label. Never estimate rates from them.",
                     "Tune on validation. Freeze the model before the single test evaluation.",
                     "Compare random and oldest-cache-first checks at 10 of 50 events per run.",
                     "The simulator creates errors only through stale data. Do not claim general reliability."])
    (dest / "manifest.json").write_text(json.dumps(info, indent=2)+"\n", encoding="utf-8")
    return info


def main():
    logging.getLogger("state_aware_runtime").setLevel(logging.ERROR)
    print("Generating scripted VeriSense AI workflows. The Step 5 pilot stays separate.", flush=True)
    with TemporaryDirectory(dir=OUT.parent, prefix=".step7-") as staging:
        folder = Path(staging) / "dataset"
        folder.mkdir()
        info = build(folder)
        if OUT.exists():
            if any(not (OUT/f.name).is_file() or (OUT/f.name).read_bytes() != f.read_bytes()
                   for f in folder.iterdir()):
                raise SystemExit("Existing step7_v1 differs. Keep it and choose a new output folder.")
            print("Existing files match. No overwrite.")
        else:
            folder.rename(OUT)
    print("Base workflows: 300 | Runtime runs: 600 | Event rows: 30000")
    for split, n in info["counts"].items():
        print(f"{split:10} {n['workflows']:3} workflows  {n['rows']:5} rows")
    print("Model features:", len(FEATURES))
    print("Training errors:", info["training_errors"])
    print("Stale training rows with correct output:", info["stale_training_rows"]-info["training_errors"])
    print("Workflow overlap: 0 | Prefix checks passed")
    print("Saved ml/step7_v1/ | See manifest.json for column definitions.")
    print("VERISENSE_STEP7_OK")


if __name__ == "__main__":
    main()
