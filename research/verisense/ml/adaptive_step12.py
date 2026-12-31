#!/usr/bin/env python3
"""VeriSense AI Step 12. Let the Step 11 agent request an ML-prioritized sensor review.

Run from VeriSense-Recovery using Python 3.12 and the Step 9 virtual environment.
Example: python -u ml/adaptive_step12.py --run9 run-5t19mllf
Pass only a Step 9 run you trained locally. Never load downloaded joblib files.
Only the source simulator knows the current inputs. It authorizes a limited
number of checks. The full-source grader runs after the decisions are saved.
"""
from __future__ import annotations

import argparse
import datetime as dt
import http.client
import json
import logging
import os
from pathlib import Path
import re
from random import Random
import sys
from tempfile import mkdtemp, TemporaryDirectory
import time

ML = Path(__file__).resolve().parent
ROOT = ML.parent
sys.path[:0] = [str(ML), str(ROOT / "llm"), str(ROOT), str(ROOT / "src")]
for file in ("ml/build_features.py", "ml/train_risk.py", "ml/feature_study.py",
             "llm/ollama_step10.py", "llm/agent_step11.py"):
    if not (ROOT / file).is_file():
        raise SystemExit(f"STEP12_ERROR: missing {file} under {ROOT}")

# Step 8 sets thread limits before importing NumPy and scikit-learn.
import feature_study as f9
import build_features as f7
import agent_step11 as a
import joblib
import numpy as np
import pandas as pd
import sklearn
from lab.guard import satisfies

o = a.o
STEPS = 50
PER_WINDOW = 6
WINDOWS = 10
MEAN, FLOOR, CAP = 10, 5, 15
SEED = 1207229
ACTIVE = "ML adaptive"
MODEL = "hist_plus"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_model(run9):
    """Restrict deserialization to the user's named local training run."""
    require(re.fullmatch(r"run-[A-Za-z0-9_-]+", run9), "Provide the Step 9 run folder name only.")
    base = ML / "step9" / run9
    path, meta = base / "chosen_model.joblib", base / "run.json"
    require(all(p.is_file() for p in (path, meta)), f"Missing Step 9 files under {base}")
    require(not any(p.is_symlink() for p in (ML / "step9", base, path, meta))
            and path.stat().st_uid == os.getuid(), "Use a locally generated Step 9 model owned by this user.")
    info = json.loads(meta.read_text(encoding="utf-8"))
    require(info.get("selected") == MODEL and info.get("target") == "initial_error",
            "Expected Step 9 Boosting + margins for initial_error.")
    require(info.get("sklearn") == sklearn.__version__, "Use the same scikit-learn version as Step 9.")
    require(info.get("input_order") == list(f7.FEATURES) + f9.MARGINS,
            "Feature order differs from Step 7 plus Step 9 margins.")
    model = joblib.load(path)
    require(isinstance(model, f9.HistGradientBoostingClassifier)
            and list(model.feature_names_in_) == info["input_order"]
            and list(model.classes_) == [0, 1], "Wrong model or feature schema.")
    return model, o.sha256(path)


def allocate(scores, ties, low, high):
    """One closed window, without labels. Reserve low per run, then pool up to high."""
    s, t = np.asarray(scores), np.asarray(ties)
    require(s.shape == t.shape == (PER_WINDOW, STEPS), "Unexpected window shape")
    require(np.isfinite(s).all() and len(np.unique(t)) == s.size, "Invalid scores or tie keys")
    require(0 <= low <= MEAN <= high <= STEPS, "Infeasible quota")
    order = np.lexsort((t.ravel(), -s.ravel()))
    ranks = np.zeros(PER_WINDOW, dtype=int)
    guaranteed, flex = [], []
    for i in order:
        group = i // STEPS
        if ranks[group] < low:
            guaranteed.append(i)
        elif ranks[group] < high:
            flex.append(i)
        ranks[group] += 1
    picks = np.zeros(s.size, dtype=bool)
    quota = PER_WINDOW * MEAN
    picks[guaranteed + flex[:quota-len(guaranteed)]] = True
    picks = picks.reshape(s.shape)
    count = picks.sum(axis=1)
    require(picks.sum() == quota and np.all((low <= count) & (count <= high)), "Review budget failed")
    return picks.ravel()


def policies(scores, ages, w):
    """All methods share the same label-independent tie order within the window."""
    rng = np.random.default_rng(SEED + w)
    shape = (PER_WINDOW, STEPS)
    ties = rng.permutation(PER_WINDOW * STEPS).reshape(shape)
    risk = np.asarray(scores, dtype=float).reshape(shape)
    age = np.asarray(ages, dtype=float).reshape(shape)
    return {
        "Random fixed": allocate(rng.random(shape), ties, MEAN, MEAN),
        "Oldest fixed": allocate(age, ties, MEAN, MEAN),
        "Oldest adaptive": allocate(age, ties, FLOOR, CAP),
        "ML fixed": allocate(risk, ties, MEAN, MEAN),
        ACTIVE: allocate(risk, ties, FLOOR, CAP),
    }


class SimulatedSource:
    """Private synthetic readings. A check returns one verdict and consumes one slot."""
    def __init__(self):
        self._values = {}
        self._paid = {}
        self._closed = False
        self._ready = False

    def prepare(self):
        require(not self._ready, "Cannot redraw this sample")
        self._ready = True
        windows = []
        ids = set()
        for w in range(WINDOWS):
            # Different source trajectories in every run, even across delivery profiles.
            profiles = ["brief", "bursty"] * (PER_WINDOW // 2)
            Random(SEED+w).shuffle(profiles)
            current = []
            for j, profile in enumerate(profiles):
                group = f"s12-sensor-{SEED}-{w:02d}-{j:02d}"
                require(group not in ids, "Repeated source identifier")
                ids.add(group)
                source = tuple(f7.stream("sensor", group))
                visible = tuple(f7.observe(source, group, profile))
                require(len(source) == len(visible) == STEPS, "Unexpected source length")
                for i, pair in enumerate(source):
                    self._values[w, j, i] = pair
                current.append((group, profile, visible))
            windows.append(current)
        return windows

    def check(self, key, code):
        require(not self._closed and key in self._values and key not in self._paid,
                "Invalid or repeated source check")
        w, j, _ = key
        require(sum(k[0] == w for k in self._paid) < PER_WINDOW * MEAN
                and sum(k[:2] == (w, j) for k in self._paid) < CAP, "Source budget exceeded")
        verdict = bool(satisfies("sensor", self._values[key], code))
        self._paid[key] = verdict
        return verdict

    def finish(self, directory):
        require(not self._closed, "Already evaluated")
        require(len(self._paid) == WINDOWS * PER_WINDOW * MEAN, "Incomplete source review")
        for w in range(WINDOWS):
            counts = [sum(k[:2] == (w, j) for k in self._paid) for j in range(PER_WINDOW)]
            require(sum(counts) == PER_WINDOW * MEAN and min(counts) >= FLOOR and max(counts) <= CAP,
                    "Source audit does not match policy")
        path = directory / "decisions.csv"
        require(path.is_file(), "Decisions must be saved before grading")
        saved = pd.read_csv(path)
        require(len(saved) == len(self._values), "Missing decisions")
        self._closed = True
        seen, result = set(), []
        for row in saved.itertuples(index=False):
            k = (row.window, row.run, row.tick)
            require(k in self._values and k not in seen, "Unexpected duplicate or unknown row")
            seen.add(k)
            t, h = self._values[k]
            # Separate arithmetic grader. No rule labels go back to the model or controller.
            expected = int(t > 35) + 2 * int(h >= 80)
            error = int(expected != row.candidate)
            require(bool(row.selected) == (k in self._paid), "Check log mismatch")
            if k in self._paid:
                require(self._paid[k] == (error == 0) and
                        row.decision == ("FLAGGED" if error else "VERIFIED"), "Verdict mismatch")
            else:
                require(row.decision == "UNCHECKED", "Unchecked output was marked verified")
            result.append([t, h, expected, error])
        return pd.DataFrame(result, columns=["source_temp", "source_rh", "expected", "initial_error"])


def produce(window, root):
    """A trusted tool sees cache-delivered pairs, never hidden current readings."""
    rows, features = [], []
    for j, (group, profile, delivered) in enumerate(window):
        pairs = tuple(pair for pair, age in delivered)
        case = a.SensorCase("sensor", STEPS, 0, "clean", pairs)
        with TemporaryDirectory(dir=root, prefix="runtime-") as scratch:
            tool = a.LabTool(case, "select", Path(scratch), group)
            for i in range(STEPS):
                act = a.ActionProposal(action_type="tool_call", tool_name="emit", parameters={"index": i})
                require(tool.execute(act).success, "Sensor tool failed")
            require(tool.resumed and tool.boundary_ok and tool.log.agrees(), "Checkpoint or receipt failed")
            codes = list(tool.log.produced)
            require(len(codes) == STEPS and tool.log.snapshot() == codes, "Candidate file mismatch")
            # Free local consistency checks are distinct from source lookups.
            require(a.inspect_files(tool.log.out, "sensor", pairs)[0], "Cached-input consistency failed")
        encoded = list(f7.encode_history("sensor", delivered, codes))
        require(encoded[:25] == list(f7.encode_history("sensor", delivered[:25], codes[:25])),
                "Future values changed earlier features")
        features.extend(encoded)
        for i, ((pair, age), code) in enumerate(zip(delivered, codes, strict=True)):
            rows.append(dict(run=j, workflow=group, profile=profile, tick=i, seen_temp=pair[0],
                             seen_rh=pair[1], cache_age=age, candidate=code))
    return pd.DataFrame(rows), pd.DataFrame(features, columns=list(f7.FEATURES))


def score_window(model, features, w):
    x = f9.matrix(features, MODEL)
    require(list(x.columns) == list(model.feature_names_in_) and np.isfinite(x.to_numpy()).all(),
            "Invalid scoring matrix")
    score = model.predict_proba(x)[:, 1]
    require(np.all((score >= 0) & (score <= 1)), "Non-finite risk score")
    return score, policies(score, features.cache_age.to_numpy(), w)


def csv_file(path, table):
    table.to_csv(path, index=False, mode="x", float_format="%.17g", lineterminator="\n")


class Review(a.Batch):
    """Use Step 11's dispatch guard, with a sensor review in place of a release."""
    def __init__(self, root, model, source):
        super().__init__(root)
        self.model = model
        self.source = source
        self.plan = None
        self.saved_hash = None

    def read(self):
        self.windows = self.source.prepare()
        return {"windows": len(self.windows), "runs_per_window": PER_WINDOW, "readings_per_run": STEPS}

    def calculate(self):
        parts = []
        self.names = []
        for w, window in enumerate(self.windows):
            rows, x = produce(window, self.root)
            score, choices = score_window(self.model, x, w)
            rows.insert(0, "window", w)
            rows["ml_score"] = score
            self.names = list(choices)
            for name, mask in choices.items():
                rows[name] = mask.astype(int)
            parts.append(rows)
        self.plan = pd.concat(parts, ignore_index=True)
        require(self.plan.workflow.nunique() == PER_WINDOW * WINDOWS, "Workflow IDs overlap")
        file = self.root / "review_plan.csv"
        csv_file(file, self.plan)
        self.saved_hash = o.sha256(file)
        return {"computed": len(self.plan), "source_checks_planned": int(self.plan[ACTIVE].sum())}

    def stage(self):
        # Only flags are staged, with no publication or automatic repair.
        path = self.root / "review_plan.csv"
        require(self.saved_hash == o.sha256(path), "Plan changed before verification")
        saved = pd.read_csv(path, float_precision="round_trip")
        pd.testing.assert_frame_equal(saved, self.plan, check_exact=True)
        decisions = saved[["window", "run", "tick", "workflow", "candidate"]].copy()
        decisions["selected"] = saved[ACTIVE]
        flags = []
        for row in decisions.itertuples(index=False):
            if row.selected:
                ok = self.source.check((row.window, row.run, row.tick), int(row.candidate))
                flags.append("VERIFIED" if ok else "FLAGGED")
            else:
                flags.append("UNCHECKED")
        decisions["decision"] = flags
        csv_file(self.root / "decisions.csv", decisions)
        self.decisions = decisions
        return {"report": "REVIEW_ONLY", "flagged": flags.count("FLAGGED"),
                "verified": flags.count("VERIFIED"), "unchecked": flags.count("UNCHECKED")}


def grade(agent, source, out):
    require(tuple(agent.done) == a.ORDER, "Agent did not complete all three tools")
    labels = source.finish(agent.root)
    require(o.sha256(agent.root / "review_plan.csv") == agent.saved_hash, "Plan changed after checks")
    frame = pd.concat([agent.plan, agent.decisions[["decision"]], labels], axis=1)
    errors = frame.initial_error
    total = int(errors.sum())
    require(total > 0, "No errors in this sample, recall is undefined")
    require(not ((frame.cache_age == 0) & (errors == 1)).any(), "Unexpected fresh-input error")
    csv_file(out / "offline_grades.csv", frame)
    by_run = frame[["window", "run", "workflow", "profile", "initial_error"]].copy()
    by_run["source_checks"] = frame[ACTIVE]
    by_run["flagged"] = (frame.decision == "FLAGGED").astype(int)
    by_run["unchecked_errors"] = errors * (1 - frame[ACTIVE])
    counts = by_run.groupby(["window", "run", "workflow", "profile"], as_index=False).sum()
    counts["outcome"] = np.where(counts.flagged > 0, "FLAGS_FOUND", "PARTIAL_REVIEW")
    csv_file(out / "run_summary.csv", counts)
    result = []
    print(f"\nOffline comparison | {len(frame):,} outputs | {total} errors | {WINDOWS} windows")
    print(f"{'Method':20} {'Checks':>6} {'Caught':>7} {'Missed':>7} {'Recall':>9}")
    for name in agent.names:
        selected = frame[name]
        checks = int(selected.sum())
        hits = int((errors * selected).sum())
        require(checks == WINDOWS * PER_WINDOW * MEAN, "Unequal budgets")
        if name == ACTIVE:
            require(hits == int(counts.flagged.sum()), "Live and offline checks differ")
        result.append(dict(method=name, checks=checks, errors=total, caught=hits,
                           missed=total-hits, recall=hits/total, precision=hits/checks))
        print(f"{name:20} {checks:6} {hits:7} {total-hits:7} {hits/total:8.2%}")
    csv_file(out / "comparison.csv", pd.DataFrame(result))
    paired = []
    for w, rows in frame.groupby("window"):
        paired.append(dict(window=int(w), errors=int(rows.initial_error.sum()),
                           **{key: int((rows[key] * rows.initial_error).sum()) for key in agent.names}))
    windows = pd.DataFrame(paired)
    csv_file(out / "window_hits.csv", windows)
    # Paired resampling of complete windows preserves competition for shared checks.
    rng = np.random.default_rng(SEED + 1000)
    draw = rng.integers(0, len(windows), size=(5000, len(windows)))
    denominators = windows.errors.to_numpy()[draw].sum(axis=1)
    diffs = []
    for other in ("ML fixed", "Oldest adaptive"):
        delta = (windows[ACTIVE] - windows[other]).to_numpy()
        sim = delta[draw].sum(axis=1)
        valid = denominators > 0
        lower, upper = np.percentile(100 * sim[valid] / denominators[valid], [2.5, 97.5])
        diffs.append(dict(baseline=other, net_errors=int(delta.sum()),
                          delta_pp=100*int(delta.sum())/total, lower95_pp=float(lower),
                          upper95_pp=float(upper), valid_draws=int(valid.sum())))
    csv_file(out / "paired.csv", pd.DataFrame(diffs))
    print(f"ML adaptive vs ML fixed: {diffs[0]['net_errors']:+d} errors selected, "
          f"{diffs[0]['delta_pp']:+.2f} pp (descriptive 95% interval "
          f"{diffs[0]['lower95_pp']:+.2f} to {diffs[0]['upper95_pp']:+.2f})")
    print(f"Source checks per run: {counts.source_checks.min()} to {counts.source_checks.max()}")
    print("Live decisions:", " | ".join(f"{k}: {int((frame.decision == k).sum())}"
                                        for k in ("VERIFIED", "FLAGGED", "UNCHECKED")))
    return result, diffs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run9", required=True, help="Name of your own local Step 9 run, e.g. run-5t19mllf")
    args = parser.parse_args()
    logging.getLogger("state_aware_runtime").setLevel(logging.ERROR)
    require(f7.STEPS == STEPS and list(f7.FEATURES) == f9.base.FEATURES,
            "Step 7 and Step 8 schemas differ")
    model, fingerprint = read_model(args.run9)
    print(f"Loaded {args.run9} | Boosting + margins | {model.n_features_in_} features")
    binary = o.CACHE / f"v{o.VERSION}" / "bin" / "ollama"
    require(binary.is_file(), "Run in the same WSL account used for Step 11.")
    (ROOT / "runs").mkdir(exist_ok=True)
    out = Path(mkdtemp(prefix="step12-", dir=ROOT / "runs"))
    print("Run folder:", out.relative_to(ROOT))
    source = SimulatedSource()
    review = Review(out / "review", model, source)
    print("60 new synthetic sensor runs. ML ranks candidate errors from cached readings.")
    print("Each six-run group shares 60 source checks, with 5 to 15 per run.")
    gpu = o.gpu_info()
    with o.serve(binary, out / "ollama.log") as port:
        tag = o.find_model(o.api(port, "tags")["models"])
        require(tag and tag.get("digest") and not tag.get("remote_host") and not tag.get("remote_model"),
                "Step 10 local model not found. No download was attempted.")
        digest = tag["digest"].removeprefix("sha256:")
        print(f"Using cached {o.MODEL} | {digest[:12]} | first turn includes model loading")
        if digest != o.REFERENCE_DIGEST:
            print("Warning: different model digest from Step 10.")
        calls = a.choose_and_run(review, lambda body: o.api(port, "chat", body, timeout=600),
                                 out / "calls.jsonl")
        loaded = o.find_model(o.api(port, "ps")["models"]) or {}
        if loaded.get("digest"):
            require(loaded["digest"].removeprefix("sha256:") == digest, "Model changed during run")
        vram = loaded.get("size_vram")
    print("Model GPU memory:", "unconfirmed" if vram is None else f"{vram / 2**20:.0f} MiB")
    print("Saved review decisions. Full synthetic grading starts now.")
    results, paired = grade(review, source, out)
    files = [Path(__file__).resolve(), ML / "build_features.py", ML / "train_risk.py",
             ML / "feature_study.py", ROOT / "llm/agent_step11.py", ROOT / "llm/ollama_step10.py",
             ROOT / "lab/guard.py", ROOT / "lab/run.py", ROOT / "benchmarks/workflows.py",
             ROOT / "my_first_check.py"]
    a.save(out / "summary.json", dict(
        study="Step 12 synthetic sensor review", finished_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
        step9_run=args.run9, model=MODEL, model_sha256=fingerprint, features=list(model.feature_names_in_),
        agent_model=o.MODEL, agent_digest=digest, ollama_version=o.VERSION, nvidia_device=gpu,
        size_vram_bytes=vram, model_turns=len(calls), completed=review.done,
        retries=sum(r["protocol"] == "constrained" for r in calls),
        input_tokens=sum(r["input_tokens"] or 0 for r in calls),
        output_tokens=sum(r["output_tokens"] or 0 for r in calls),
        generator_seed=f7.SEED, namespace_seed=SEED, windows=WINDOWS, runs_per_window=PER_WINDOW,
        events_per_run=STEPS, mean_checks=MEAN, min_checks=FLOOR, max_checks=CAP,
        active_policy=ACTIVE, comparison=results, paired=paired, review_plan_sha256=review.saved_hash,
        python=sys.version.split()[0], sklearn=sklearn.__version__, numpy=np.__version__, pandas=pd.__version__,
        sources={str(p.relative_to(ROOT)): o.sha256(p) for p in files},
        limitations=["Offline grouped allocation, using all scores in each complete six-run window.",
                     "One guided agent session. Calculator outputs are produced by Python.",
                     "Only the active policy queries the simulator during review.",
                     "The 600-check budget excludes local consistency checks and the later offline grader.",
                     "Same generator family as training. No test split, repair or external actions.",
                     "Percentile intervals use 5000 paired resamples of 10 whole windows, conditional on the model."]))
    print("Saved comparison.csv, review/decisions.csv, offline_grades.csv and summary.json.")
    print("Review only. No automatic repairs. Step 7 test split untouched.")
    print("VERISENSE_STEP12_OK")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("Stopped. Use the same command to start a fresh run.")
    except (ValueError, TypeError, RuntimeError, KeyError, OSError, http.client.HTTPException) as exc:
        sys.exit(f"STEP12_ERROR: {exc}")

