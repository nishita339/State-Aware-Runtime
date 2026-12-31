"""VeriSense AI step 8 | Train two risk rankers and validate a 10-of-50 check policy.

Run from the VeriSense-Recovery directory: python ml/train_risk.py
Only the six training and validation CSVs are used. No test data are loaded.
Scores rank already emitted proposals before optional checks in each complete batch.
"""
from pathlib import Path
import os
for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[name] = "1"

import hashlib
import json
import platform
from tempfile import mkdtemp
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, confusion_matrix
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

ML = Path(__file__).resolve().parent
DATA = ML / "step7_v1"
SEED, CHECKS, STEPS = 7229, 10, 50
FEATURES = ("is_sensor is_orders is_stock cache_age seen_a seen_b candidate "
            "last_jump_a last_jump_b misses_last5 changes_last5 outputs_changed_last5").split()
NAMES = {"random": "Random", "age": "Oldest data first",
         "lr": "Logistic regression", "rf": "Random forest"}
DOMAINS = ("sensor", "orders", "stock")
HASHES = {}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def load(split):
    """Read aligned tables in their original order. Never join by target values."""
    require(split in ("train", "validation"), "Step 8 uses development data only.")
    tables = []
    for prefix in ("X", "y", "groups"):
        path = DATA / f"{prefix}_{split}.csv"
        if not path.is_file():
            raise SystemExit(f"Missing {path.name}. Place this script inside ml/ after Step 7.")
        HASHES[path.name] = hashlib.sha256(path.read_bytes()).hexdigest()
        tables.append(pd.read_csv(path))
    X, target, meta = tables
    expected = 210 if split == "train" else 45
    require(list(X) == FEATURES and list(target) == ["initial_error"], "Unexpected schema")
    require(list(meta) == ["workflow_id", "profile", "event"], "Wrong group columns")
    require(len(X) == len(meta) == len(target) == expected * 100, "Incomplete split")
    require(all(not t.isna().any().any() for t in tables), "Missing values")
    require(np.isfinite(X.to_numpy(dtype=float)).all(), "Non-finite feature")
    require(set(target.initial_error.unique()) == {0, 1}, "Expected binary labels")
    require(not meta.duplicated().any(), "Duplicate event key")
    require(set(meta.profile) == {"brief", "bursty"}, "Unknown profile")
    require(meta.workflow_id.nunique() == expected, "Unexpected workflow count")
    require(set(meta.event) == set(range(STEPS)), "Unexpected event index")
    require(meta.groupby(["workflow_id","profile"]).size().eq(STEPS).all(),
            "Each run must have exactly 50 events")
    require(meta.groupby("workflow_id").size().eq(100).all(), "Unpaired profiles")
    meta = meta.copy()
    meta["domain"] = meta.workflow_id.str.split("-").str[0]
    require(set(meta.domain) == set(DOMAINS), "Domain missing")
    for d in DOMAINS:
        require(X["is_"+d].eq((meta.domain == d).astype(int)).all(), "Misaligned tables")
    require(np.array_equal(meta.event.to_numpy(), np.arange(len(X)) % STEPS),
            "Step 7 row order changed")
    require(not ((X.cache_age == 0) & (target.initial_error == 1)).any(),
            "Fresh reads must be correct in this simulator. Check row alignment.")
    return X, target.initial_error.to_numpy(dtype=int), meta


def estimators():
    # Each call returns a new estimator. Scaling is fitted inside each fold.
    return {
        "lr": make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=1500)),
        "rf": RandomForestClassifier(n_estimators=160, min_samples_leaf=8,
                                     max_features="sqrt", n_jobs=1, random_state=SEED)
    }


def out_of_fold(X, y, meta):
    """Keep both cache profiles and every event of a workflow in the same fold."""
    groups = meta.workflow_id.to_numpy()
    scores = {m: np.full(len(X), np.nan) for m in ("lr", "rf")}
    folds = np.zeros(len(X), dtype=int)
    for k, (fit, held) in enumerate(GroupKFold(n_splits=5).split(X, y, groups), 1):
        require(not set(groups[fit]).intersection(groups[held]), "Fold overlap")
        folds[held] = k
        for key, model in estimators().items():
            model.fit(X.iloc[fit], y[fit])
            scores[key][held] = model.predict_proba(X.iloc[held])[:, 1]
        print(f"  Fold {k}/5 | {len(set(groups[held]))} workflows held out", flush=True)
    require((folds > 0).all(), "Missing held-out prediction")
    return scores, folds


def make_choices(X, meta, learned, seed):
    """Exactly ten checks for every method in every run. This function sees no y."""
    rng = np.random.default_rng(seed)
    scores = {"random": rng.random(len(X)),
              "age": X.cache_age.to_numpy(dtype=float), **learned}
    # Shared random priorities break equal scores without looking at target labels.
    ties = rng.permutation(len(X))
    batches = list(meta.groupby(["workflow_id", "profile"], sort=True).indices.values())
    choices = {}
    for method, score in scores.items():
        require(np.isfinite(score).all(), "Missing score")
        picked = np.zeros(len(X), dtype=bool)
        for idx in batches:
            ranking = np.lexsort((ties[idx], -score[idx]))
            picked[idx[ranking[:CHECKS]]] = True
        require(all(picked[idx].sum() == CHECKS for idx in batches), "Unequal budget")
        choices[method] = picked
    return scores, choices


def evaluate(y, meta, scores, choices):
    """A positive prediction means 'send this output for a check'."""
    rows = []
    for d in ("all", *DOMAINS):
        mask = np.ones(len(y), dtype=bool) if d == "all" else (meta.domain == d).to_numpy()
        for m, chosen in choices.items():
            truth = y[mask]
            tn, fp, fn, tp = confusion_matrix(truth, chosen[mask].astype(int),
                                               labels=[0,1]).ravel()
            rows.append(dict(domain=d, method=m, rows=len(truth), checks=tp+fp,
                errors=tp+fn, caught=tp, missed=fn, correct_checked=fp, correct_skipped=tn,
                precision=tp/(tp+fp), recall=tp/(tp+fn) if tp+fn else np.nan,
                f1=2*tp/(2*tp+fp+fn), average_precision=(
                    average_precision_score(truth, scores[m][mask]) if tp+fn else np.nan)))
    return pd.DataFrame(rows)


def paired_interval(meta, y, picked, other):
    """Paired, domain-stratified bootstrap of the micro-recall difference, in points."""
    # Preserve all 100 correlated rows from each sampled source trajectory.
    clusters = meta[["domain", "workflow_id"]].copy()
    clusters["errors"] = y
    clusters["diff"] = (picked.astype(int) - other.astype(int)) * y
    sums = clusters.groupby(["domain","workflow_id"])[["diff","errors"]].sum()
    rng = np.random.default_rng(SEED+2)
    samples = np.zeros((5000, 2), dtype=int)
    for d in DOMAINS:
        group = sums.loc[d].to_numpy(dtype=int)
        draw = rng.integers(len(group), size=(5000, len(group)))
        samples += group[draw].sum(axis=1)
    samples = samples[samples[:, 1] > 0]
    low, high = np.quantile(100*samples[:, 0]/samples[:, 1], [0.025, 0.975])
    return float(100*sums["diff"].sum()/y.sum()), float(low), float(high)


def run():
    X, y, meta = load("train")
    print(f"Training on {len(X):,} rows from {meta.workflow_id.nunique()} workflows.", flush=True)
    oof, folds = out_of_fold(X, y, meta)
    cv_scores, cv_picks = make_choices(X, meta, oof, SEED)
    cv = evaluate(y, meta, cv_scores, cv_picks)
    # Choose between the two learners BEFORE accessing the validation set.
    hits = cv[cv.domain == "all"].set_index("method").caught
    selected = "rf" if hits["rf"] > hits["lr"] else "lr"
    print(f"Training CV selection: {NAMES[selected]} ({hits[selected]}/{int(y.sum())} errors covered)")
    models = estimators()
    for model in models.values():
        model.fit(X, y)

    V, truth, vm = load("validation")
    require(set(meta.workflow_id).isdisjoint(vm.workflow_id), "Train/validation overlap")
    probs = {key: est.predict_proba(V)[:, 1] for key, est in models.items()}
    scores, choices = make_choices(V, vm, probs, SEED+1)
    results = evaluate(truth, vm, scores, choices)
    full = results[results.domain == "all"].set_index("method")
    diff, low, high = paired_interval(vm, truth, choices[selected], choices["age"])
    print(f"\nValidation: {len(V)} rows | {truth.sum()} errors | 45 workflows | 90 runs")
    print(f"Budget: {CHECKS}/{STEPS} per run | {int(full.checks.iloc[0])} checks per method")
    print(f"{'Method':23} {'Caught':>6} {'Missed':>7} {'Precision':>10} {'Recall':>9} {'F1':>8} {'AP':>8}")
    for m, r in full.iterrows():
        print(f"{NAMES[m]:23} {int(r.caught):6} {int(r.missed):7} {r.precision:10.2%} "
              f"{r.recall:9.2%} {r.f1:8.3f} {r.average_precision:8.3f}")
    print(f"Selected ML vs age, recall difference: {diff:+.2f} pp (95% bootstrap {low:+.2f} to {high:+.2f})")
    print("These are synthetic review decisions. No output was repaired, blocked or changed.")

    parent = ML/"step8"
    parent.mkdir(exist_ok=True)
    dest = Path(mkdtemp(prefix="run-", dir=parent))
    def csv(frame, name):
        frame.to_csv(dest/name, index=False, float_format="%.12g", lineterminator="\n")
    csv(cv, "training_cv.csv")
    csv(results, "validation_metrics.csv")
    cv_ids = meta[["workflow_id","domain"]].copy()
    cv_ids["held_out_fold"] = folds
    csv(cv_ids.drop_duplicates(), "training_folds.csv")
    audit = vm.copy()
    audit["initial_error"] = truth
    for m in NAMES:
        audit[m+"_score"] = scores[m]
        audit[m+"_checked"] = choices[m].astype(int)
    csv(audit, "validation_events.csv")
    for m, model in models.items():
        joblib.dump(model, dest/(m+".joblib"), compress=3)
        reloaded = joblib.load(dest/(m+".joblib"))  # This process's own fresh file only.
        require(np.allclose(reloaded.predict_proba(V)[:,1], probs[m]), "Model save failed")
    info = {
        "target":"initial_error", "feature_order":FEATURES, "seed":SEED,
        "cross_validation":"5 folds grouped by workflow_id, both profiles kept together",
        "selection":"max training out-of-fold micro recall at 10 per 50, LR wins a tie",
        "selected_ml":selected, "baseline":"age", "validation_tie_seed":SEED+1,
        "budget_per_batch":CHECKS, "batch_size":STEPS,
        "interval":"5000 paired workflow resamples, stratified by domain, fixed fitted model",
        "ml_minus_age_recall_pp":{"estimate":diff, "lower95":low, "upper95":high},
        "input_sha256":HASHES, "test_data_loaded":False,
        "versions":{"python":platform.python_version(),"sklearn":sklearn.__version__,
                    "numpy":np.__version__,"pandas":pd.__version__,"joblib":joblib.__version__},
        "design":"Scripted, stale-cache simulation. Rank after a complete batch. No live LLM.",
        "notes":["AP uses raw scores pooled across events. Precision, recall and F1 use the fixed quota.",
                 "Random is one seeded realization. Uniform random checks have 20% expected error recall.",
                 "Caught means the erroneous output was selected for review, assuming a perfect checker.",
                 "No verifier cost, repair, deployment benefit or real-world fault rate is measured.",
                 "Validation audit outputs contain labels. Never feed them to the model.",
                 "Only load model files you produced and trust."]
    }
    (dest/"run.json").write_text(json.dumps(info, indent=2)+"\n", encoding="utf-8")
    plot(full, selected, dest/"validation.png")
    print("Saved:", dest.relative_to(ML.parent))
    print("Test set untouched.")
    print("VERISENSE_STEP8_OK")


def plot(full, selected, file):
    """Performance at the declared review quota and the corresponding confusion matrix."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    navy, teal, grey, orange = "#112f40", "#007568", "#536e7b", "#b2411e"
    fig = plt.figure(figsize=(13,6.2), facecolor="#ffffff")
    def label(x,y,s,size=11,color=navy,bold=False,align="left"):
        fig.text(x,y,s,size=size,color=color,weight="bold" if bold else "normal",ha=align)
    n = int(full.errors.iloc[0])
    budget = int(full.checks.iloc[0])
    label(.035,.92,"VeriSense AI    /    VALIDATION                                           SYNTHETIC SENSOR, ORDER AND STOCK WORKFLOWS",10,teal,True)
    label(.035,.827,"Which errors were selected for review?",23,navy,True)
    label(.035,.764,f"Each method checks {budget} of {int(full.rows.iloc[0]):,} outputs, with exactly 10 checks per 50-event batch.",12,grey)
    label(.035,.653,f"Coverage of {n} incorrect outputs",14,navy,True)
    for i, (key,r) in enumerate(full.iterrows()):
        y=.556-i*.102
        label(.035,y,NAMES[key],11,teal if key==selected else navy,key==selected)
        for width,color in [(1,"#e8eff1"), (r.recall,teal if key==selected else "#7193a7")]:
            fig.add_artist(Rectangle((.209,y-.007),.236*width,.034,transform=fig.transFigure,
                                     facecolor=color,edgecolor="none"))
        label(.465,y,f"{int(r.caught)}  ({r.recall:.1%})",11,navy,True)
    label(.035,.145,"Random uses one fixed seed. Its expected coverage is 20%.",10,grey)
    label(.608,.653,NAMES[selected]+" · validation",14,navy,True)
    label(.608,.592,"Training folds determined the highlighted model.",10,grey)
    label(.785,.52,"Checked",10,grey,True,"center")
    label(.902,.52,"Skipped",10,grey,True,"center")
    r=full.loc[selected]
    for j,(name,cells) in enumerate([("Incorrect",[r.caught,r.missed]),
                                    ("Correct",[r.correct_checked,r.correct_skipped])]):
        y=.397-j*.132
        label(.608,y+.006,name,11,navy,True)
        for i,number in enumerate(cells):
            x=[.785,.902][i]
            fig.add_artist(Rectangle((x-.056,y-.025),.112,.121, transform=fig.transFigure,
                         facecolor=("#d9f1e9","#feebe3")[i] if not j else "#eef3f5",edgecolor="none"))
            label(x,y+.005,f"{int(number):,}",18,[teal,orange][i] if not j else navy,True,"center")
    label(.608,.145,"A check is a review decision. No repair is simulated.",10,grey)
    fig.add_artist(Rectangle((.035,.099),.93,.002,transform=fig.transFigure,facecolor="#ccdadf"))
    label(.035,.047,"45 source workflows  /  2 delivery profiles each  /  90 paired batches",10,grey)
    label(.965,.047,"Test set held back",10,teal,True,"right")
    fig.savefig(file,dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    run()

