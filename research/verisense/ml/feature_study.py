"""VeriSense AI step 9. Compare models and measure the effect of removing groups of inputs.

Place next to train_risk.py, then run python ml/feature_study.py.
No serialized model is needed. The original forest is refitted from Step 8's recipe.
The only input data are the six train/validation CSVs from Step 7.
"""
from pathlib import Path
import json
import platform
from tempfile import mkdtemp

# Step 8 sets single-thread limits before importing numeric libraries.
import train_risk as base
import joblib
import numpy as np
import pandas as pd
import sklearn
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.model_selection import GroupKFold

SEED = base.SEED
NAMES = {
    "rf": "Step 8 forest",
    "hist": "Boosting",
    "rf_plus": "Forest + margins",
    "hist_plus": "Boosting + margins",
}
# This order is also the deterministic tie-break for model selection.
MODELS = list(NAMES)
MARGINS = ["temp_margin", "humidity_margin", "discount_margin", "stock_balance"]
REMOVALS = {
    "Cache age": ["cache_age"],
    "Age and recent misses": ["cache_age", "misses_last5"],
    "Recent changes": ["last_jump_a", "last_jump_b", "changes_last5", "outputs_changed_last5"],
    "Readings and candidate": ["seen_a", "seen_b", "candidate", *MARGINS],
    "Domain indicators": ["is_sensor", "is_orders", "is_stock", *MARGINS],
    "Added margins only": MARGINS,
}


def with_margins(X):
    """Use current visible data only. The system does not know the true source."""
    out = X.copy()
    # Sensor codes change between 35 and 36 C, or 79 and 80 percent humidity.
    out["temp_margin"] = (X.seen_a - 35.5).abs() * X.is_sensor
    out["humidity_margin"] = (X.seen_b - 79.5).abs() * X.is_sensor
    # An order qualifies for the discount at 5 units. Stock shortfall starts below zero.
    out["discount_margin"] = (X.seen_a - 4.5).abs() * X.is_orders
    out["stock_balance"] = (X.seen_a - X.seen_b) * X.is_stock
    return out


def matrix(X, name):
    base.require(name in MODELS, "Unknown model")
    return with_margins(X) if name.endswith("_plus") else X


def estimator(name):
    if name.startswith("rf"):
        return base.estimators()["rf"]
    # Turn off the estimator's internal row-level validation split.
    return HistGradientBoostingClassifier(
        learning_rate=.07, max_iter=120, max_leaf_nodes=15, min_samples_leaf=40,
        l2_regularization=2.0, early_stopping=False, random_state=SEED)


def score_fit(name, data, truth, held):
    model = estimator(name)
    model.fit(data, truth)
    return model, model.predict_proba(held)[:, 1]


def select_on_training(X, y, meta):
    """Every training row is scored by a model that never saw its workflow."""
    groups = meta.workflow_id.to_numpy()
    predictions = {name: np.full(len(y), np.nan) for name in MODELS}
    matrices = {name: matrix(X, name) for name in MODELS}
    folds = np.zeros(len(y), dtype=int)
    for k, (fit, held) in enumerate(GroupKFold(5).split(X, y, groups), 1):
        base.require(not set(groups[fit]).intersection(groups[held]), "Workflow overlap")
        folds[held] = k
        for name, data in matrices.items():
            _, predictions[name][held] = score_fit(name, data.iloc[fit], y[fit], data.iloc[held])
        print(f"  Training fold {k}/5 finished.", flush=True)
    base.require((folds > 0).all(), "Incomplete folds")
    scores, picks = base.make_choices(X, meta, predictions, SEED)
    cv = base.evaluate(y, meta, scores, picks)
    hits = {name: int(y[picks[name]].sum()) for name in MODELS}
    winner = max(MODELS, key=hits.get)
    print("Out-of-fold errors selected at 10 checks per 50 outputs")
    for name in MODELS:
        print(f"  {NAMES[name]:24} {hits[name]:4}/{int(y.sum())}")
    print(f"Chosen before validation: {NAMES[winner]}", flush=True)
    return winner, cv, folds


def ceilings(meta, y, picks):
    """After scoring, separate the quota limit from ranking errors. Never fit on this."""
    data = meta[["workflow_id", "profile", "domain"]].copy()
    data["errors"] = y
    data["selected_errors"] = y * picks
    by_batch = data.groupby(["workflow_id", "profile", "domain"], as_index=False).sum()
    by_batch["max_possible"] = by_batch.errors.clip(upper=base.CHECKS)
    by_batch["unavoidable_misses"] = by_batch.errors - by_batch.max_possible
    by_batch["ranking_gap"] = by_batch.max_possible - by_batch.selected_errors
    base.require((by_batch.ranking_gap >= 0).all(), "Impossible error count")
    return by_batch


def compare(meta, y, a, b):
    delta, lower, upper = base.paired_interval(meta, y, a, b)
    return dict(net_errors=int(y[a].sum() - y[b].sum()), recall_diff_pp=delta,
                lower95_pp=lower, upper95_pp=upper,
                gained=int(y[a & ~b].sum()), lost=int(y[b & ~a].sum()))


def ablations(X, y, V, labels, vm, name, full_picks):
    """Refit the same model with each group removed, then rerank with the same tie rule."""
    train, val = matrix(X, name), matrix(V, name)
    rows = []
    for group, raw in REMOVALS.items():
        removed = [col for col in raw if col in train.columns]
        if not removed:
            continue
        _, predicted = score_fit(name, train.drop(columns=removed), y, val.drop(columns=removed))
        _, flags = base.make_choices(V, vm, {"reduced": predicted}, SEED+1)
        reduced = flags["reduced"]
        change = compare(vm, labels, full_picks, reduced)
        rows.append(dict(group=group, columns_removed="|".join(removed),
                         selected_after_removal=int(labels[reduced].sum()), **change))
        print(f"  Without {group.lower():26} {int(labels[reduced].sum()):3} errors selected", flush=True)
    return pd.DataFrame(rows).sort_values("net_errors", ascending=False, kind="stable")


def study():
    X, y, meta = base.load("train")
    print("Fitting four candidates on the Step 8 training folds.", flush=True)
    winner, cv, folds = select_on_training(X, y, meta)
    # The test files are never opened. Step 8 validation is now an exploratory comparison.
    V, labels, vm = base.load("validation")
    base.require(set(meta.workflow_id).isdisjoint(vm.workflow_id), "Overlapping split")
    models, predicted = {}, {}
    for name in MODELS:
        models[name], predicted[name] = score_fit(name, matrix(X, name), y, matrix(V, name))
    scores, picks = base.make_choices(V, vm, predicted, SEED+1)
    valid = base.evaluate(labels, vm, scores, picks)
    selected = picks[winner]
    batch = ceilings(vm, labels, selected)
    summary = valid[valid.domain == "all"].set_index("method")
    print("\nValidation with the same check budget")
    for m, label in [("age","Oldest data first"), *NAMES.items()]:
        r = summary.loc[m]
        print(f"  {label:24} {int(r.caught):3}/{int(r.errors)} | recall {r.recall:.2%}")
    print(f"  Max with perfect ranking: {int(batch.max_possible.sum())} errors")
    pairs = pd.DataFrame([dict(model=winner, reference=m, **compare(vm, labels, selected, picks[m]))
                          for m in ("rf", "age")])
    for _, row in pairs.iterrows():
        print(f"  vs {row.reference}: {int(row.net_errors):+d} errors, {row.recall_diff_pp:+.2f} pp "
              f"(95% interval {row.lower95_pp:+.2f} to {row.upper95_pp:+.2f})")
    print("\nFeature group ablations for the chosen model", flush=True)
    drops = ablations(X, y, V, labels, vm, winner, selected)
    return X, meta, folds, models[winner], winner, cv, valid, pairs, drops, batch, vm, labels, scores, picks


def save_tables():
    (X, meta, folds, model, winner, cv, valid, pairs, drops, batch, vm, labels,
     scores, picks) = study()
    folder = base.ML / "step9"
    folder.mkdir(exist_ok=True)
    destination = Path(mkdtemp(prefix="run-", dir=folder))
    log = vm.copy()
    log["initial_error"] = labels
    for name in picks:
        log[name+"_score"] = scores[name]
        log[name+"_checked"] = picks[name].astype(int)
    valid_fold = meta[["workflow_id", "domain"]].copy()
    valid_fold["fold"] = folds
    for file, frame in [
        ("train_folds", valid_fold.drop_duplicates()), ("train_oof", cv),
        ("validation", valid), ("paired_comparison", pairs), ("feature_ablation", drops),
        ("batch_limits", batch), ("validation_audit", log)]:
        frame.to_csv(destination/f"{file}.csv", index=False, float_format="%.12g")
    model_path = destination / "chosen_model.joblib"
    joblib.dump(model, model_path, compress=3)
    reloaded = joblib.load(model_path)  # Only the file just written by this process.
    probe = matrix(X.iloc[:50], winner)
    base.require(np.allclose(model.predict_proba(probe), reloaded.predict_proba(probe)),
                 "Model persistence check failed.")
    info = {
        "selected": winner, "candidates": NAMES,
        "input_order": list(probe.columns), "extra_inputs": MARGINS if winner.endswith("_plus") else [],
        "inference": "Use matrix(X, selected) from feature_study.py before predict_proba.",
        "target": "initial_error", "seed": SEED, "training_folds": 5,
        "choice": "max training out-of-fold hits, tie broken by candidate list order",
        "checks_per_50_event_batch": base.CHECKS,
        "validation_uses": "exploratory, same synthetic validation set as Step 8",
        "reduction": "full model hits minus refitted reduced model hits",
        "uncertainty": "5000 paired workflow bootstraps stratified by domain, fixed fitted models",
        "test_loaded": False, "data_fingerprints": base.HASHES,
        "python": platform.python_version(), "sklearn": sklearn.__version__,
        "numpy": np.__version__, "pandas": pd.__version__, "joblib": joblib.__version__,
        "notes": [
            "No extra source truth or future readings in the features.",
            "Model selection and feature comparisons are exploratory. No multiplicity adjustment.",
            "Feature groups overlap. Domain and reading removals also remove the derived margins.",
            "Only risk rankings are evaluated. No tool output is blocked, verified or repaired here.",
            "The perfect-ranking upper bound uses true labels after scoring. It is not a policy."
        ]}
    (destination/"run.json").write_text(json.dumps(info, indent=2)+"\n", encoding="utf-8")
    plot(destination/"step9.png", valid, drops, batch, winner)
    print(f"\nSaved: {destination.relative_to(base.ML.parent)}")
    print("Test set untouched. Synthetic review decisions only.")
    print("VERISENSE_STEP9_OK")



def plot(file, valid, drops, batch, winner):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle
    blue, teal, muted = "#17354b", "#007468", "#536d80"
    grey, orange = "#eaf0f4", "#c95127"
    fig = plt.figure(figsize=(14, 8.0), facecolor="white")
    def text(x, y, s, size=11, c=blue, bold=False, align="left"):
        fig.text(x,y,s,ha=align,fontsize=size,color=c,weight="bold" if bold else "normal")
    def box(x,y,w,h,c):
        fig.add_artist(Rectangle((x,y),w,h,facecolor=c,transform=fig.transFigure,edgecolor="none"))
    summary = valid[valid.domain == "all"].set_index("method")
    total = int(batch.errors.sum())
    caught = int(batch.selected_errors.sum())
    too_many = int(batch.unavoidable_misses.sum())
    gap = int(batch.ranking_gap.sum())
    ceiling = total - too_many
    text(.035,.945,"VeriSense AI     /     MODEL STUDY                                 SYNTHETIC VALIDATION     •     STEP 09",10,teal,True)
    text(.035,.865,"How much can better ranking improve coverage?",23,blue,True)
    text(.035,.806,f"{NAMES[winner]} selected {caught} of {total} errors for review. The fixed limit of 10 checks per batch put {too_many} errors out of reach.",12,muted)
    x=.035
    for count,c in [(caught,teal),(gap,orange),(too_many,"#a4bacc")]:
        width=.93*count/total
        box(x,.735,width,.036,c)
        x+=width
    for x,count,s,c in [(.035,caught,"selected for review",teal),(.338,gap,"missed within the quota",orange),
                        (.664,too_many,"beyond the batch limits",muted)]:
        text(x,.684,f"{count}  {s}",12,c,True)
    box(.035,.641,.93,.002,grey)
    text(.035,.585,"Errors selected with 900 checks",15,blue,True)
    text(.545,.585,"What changed when inputs were removed?",14,blue,True)
    text(.035,.54,"The training folds chose the highlighted model.",10,muted)
    text(.545,.54,"Fewer errors selected after retraining without the group",10,muted)
    left = [("age","Oldest data first"),*NAMES.items(), ("bound","Perfect ranking")]
    for i,(name,label) in enumerate(left):
        y=.473-.062*i
        value=ceiling if name=="bound" else int(summary.loc[name,"caught"])
        color=teal if name==winner else muted
        text(.035,y,label,10.5,color,name==winner)
        box(.204,y-.003,.17,.018,grey)
        box(.204,y-.003,.17*value/total,.018,color if name==winner else "#86a3b8")
        text(.392,y,f"{value}  ({100*value/total:.1f}%)",10.5,color,name==winner)
    for i, (_,r) in enumerate(drops.iterrows()):
        y=.473-.062*i
        text(.545,y,r.group,10.5)
        box(.744,y-.003,.163,.018,grey)
        box(.744,y-.003,.163*abs(r.net_errors)/max(1, drops.net_errors.abs().max()),.018,
            orange if r.net_errors >= 0 else teal)
        text(.96,y,f"{int(r.net_errors)}",11,blue,True,"right")
    text(.035,.098,"Perfect ranking uses known answers to show the maximum.",9.5,muted)
    text(.545,.098,"Groups overlap. Their effects cannot be added.",9.5,muted)
    box(.035,.071,.93,.002,grey)
    text(.035,.027,"45 workflows   /   90 batches of 50   /   900 checks   /   Review selections only",10,muted)
    text(.965,.027,"Test split reserved",10,teal,True,"right")
    fig.savefig(file,dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    save_tables()

