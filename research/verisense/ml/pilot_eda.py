"""Step 6 | Explore the three matched sensor runs. Run python ml/pilot_eda.py.

Input: ml/pilot_labels.csv created in Step 5.
Outputs: ml/eda/summary.csv and ml/eda/replay_map.png.
Run this only on the 3 x 10 synthetic pilot. It never changes the input CSV.
"""
from pathlib import Path
import matplotlib
matplotlib.use("Agg")  # Save a PNG even in a Linux terminal without a desktop.
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd
import seaborn as sns

CONDITIONS = ["clean", "tool", "persistent"]
LABELS = ["Clean", "One-time error", "Persistent error"]


def check_pilot(df):
    """Stop if rows are missing, duplicated, mismatched or incorrectly labeled."""
    numbers = ["event", "temperature", "humidity", "emitted", "expected", "final",
               "initial_error", "remaining_error"]
    required = ["run_id", "condition", *numbers]
    if not set(required).issubset(df.columns):
        raise ValueError("Use pilot_labels.csv from Step 5. Some columns are missing.")
    if df[required].isna().any().any():
        raise ValueError("Missing values. Check the source traces before continuing.")
    if not all(pd.api.types.is_integer_dtype(df[c]) for c in numbers):
        raise ValueError("This pilot expects integer measurements, codes and labels.")
    keys = pd.MultiIndex.from_product([CONDITIONS, range(10)])
    got = pd.MultiIndex.from_frame(df[["condition", "event"]])
    if len(got) != len(keys) or not got.is_unique or len(keys.difference(got)):
        raise ValueError("Expected one row per condition and event 0 through 9.")
    if df.run_id.nunique() != 3 or df.groupby("condition").run_id.nunique().max() != 1:
        raise ValueError("There must be one distinct run per condition.")
    paired = df.groupby("event")[["temperature", "humidity", "expected"]].nunique()
    if (paired != 1).any().any():
        raise ValueError("All conditions must use the same input sequence.")
    correct = (df.temperature > 35).astype(int) + 2 * (df.humidity >= 80).astype(int)
    if (df.expected != correct).any():
        raise ValueError("The expected codes disagree with the sensor specification.")
    for column, label in [("emitted", "initial_error"), ("final", "remaining_error")]:
        if (df[label] != (df[column] != df.expected).astype(int)).any():
            raise ValueError(f"Incorrect labels in {label}. Recheck the CSV.")


def analyze(df):
    # Count each event once. A corrected error changes from 1 to 0.
    before = df.initial_error.eq(1)
    after = df.remaining_error.eq(1)
    df = df.copy()
    df["fixed"] = (before & ~after).astype(int)
    df["new_error"] = (~before & after).astype(int)
    df["status"] = np.select([before & ~after, before & after, ~before & after],
                             [1, 2, 3], default=0)
    # groupby keeps the injected conditions separate for the audit.
    summary = df.groupby("condition").agg(
        rows=("event", "size"), initial_errors=("initial_error", "sum"),
        fixed=("fixed", "sum"), new_errors=("new_error", "sum"),
        remaining_errors=("remaining_error", "sum")).loc[CONDITIONS]
    summary.loc["total"] = summary.sum()
    return df, summary


def plot_map(df, output):
    """One column per matched event. Each entry shows emitted and final codes."""
    sns.set_theme(style="white", font="DejaVu Sans")
    navy, muted = "#113645", "#476271"
    colors = ["#e8f0f2", "#027660", "#b93b1b", "#72449a"]
    df = df.copy()
    df["text"] = df.emitted.astype(str) + " → " + df.final.astype(str)
    def grid(col):
        return df.pivot(index="condition", columns="event", values=col).loc[CONDITIONS]

    fig = plt.figure(figsize=(12.5, 5.5), facecolor="white")
    ax = fig.add_axes([.18, .29, .785, .37])
    sns.heatmap(grid("status"), annot=grid("text"), fmt="", cbar=False,
                cmap=ListedColormap(colors), vmin=0, vmax=3, linewidths=3,
                linecolor="white", ax=ax, annot_kws={"fontsize":11})
    for txt, value in zip(ax.texts, grid("status").to_numpy().flat):
        txt.set_color("white" if value else navy)
        if value:
            txt.set_weight("bold")
    ax.set(xlabel="", ylabel="")
    ax.set_yticklabels(LABELS, rotation=0, fontsize=11, color=navy)
    ax.xaxis.tick_top()
    ax.set_xticklabels(range(10), rotation=0, fontsize=11, color=navy)
    ax.tick_params(length=0, pad=9)
    fig.text(.037, .915, "VeriSense AI    /    SENSOR PILOT                                         FULL REPLAY",
             fontsize=10, color="#00735e", weight="bold")
    fig.text(.037, .814, "Which errors did replay fix?", fontsize=23, weight="bold", color=navy)
    fig.text(.037, .695, "Event index", fontsize=10, weight="bold", color=muted)
    fig.text(.037, .237, "Expected code", fontsize=10, weight="bold", color=muted)
    targets = df[df.condition == "clean"].sort_values("event").expected
    for i, target in enumerate(targets):
        fig.text(.18 + .785*(i+.5)/10, .237, str(target), ha="center", fontsize=11, color=navy)
    fig.text(.037, .135, "Each cell shows the original alert code → final code.",
             fontsize=11, color=navy, weight="bold")
    x = .037
    for i, label in enumerate(["Correct throughout", "Corrected", "Still wrong", "New error"]):
        if i == 3 and not (df.status == 3).any():
            continue
        fig.add_artist(Rectangle((x, .051), .014, .032, facecolor=colors[i],
                                 edgecolor="#c6d8db" if not i else colors[i],
                                 transform=fig.transFigure))
        fig.text(x+.021, .053, label, fontsize=10, color=navy)
        x += .20 if i == 0 else .147
    fig.text(.965, .053, "1 synthetic sequence · 3 conditions", ha="right", color=muted, fontsize=10)
    fig.savefig(output, dpi=160)
    plt.close(fig)


def main():
    ml = Path(__file__).resolve().parent
    source = ml / "pilot_labels.csv"
    if not source.exists():
        raise SystemExit("Put pilot_eda.py beside ml/pilot_labels.csv from Step 5.")
    raw = pd.read_csv(source)
    check_pilot(raw)
    df, summary = analyze(raw)
    out = ml / "eda"
    out.mkdir(exist_ok=True)
    summary.to_csv(out / "summary.csv")
    plot_map(df, out / "replay_map.png")
    print("Matched events: 10 | Conditions: 3 | Missing cells: 0 | Duplicate event keys: 0")
    print(summary.to_string())
    print("\nEvents with an error before or after replay:")
    print(df.loc[df.status != 0, ["condition", "event", "temperature", "humidity",
                                 "emitted", "expected", "final"]].to_string(index=False))
    for label in ("initial_error", "remaining_error"):
        print(f"Always predicting 0 for {label}: {df[label].eq(0).mean():.1%} accuracy")
    print("One repeated input sequence. Use this for debugging, not model evaluation.")
    print("Saved ml/eda/summary.csv and ml/eda/replay_map.png")
    print("VERISENSE_STEP6_OK")


if __name__ == "__main__":
    main()
