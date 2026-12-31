"""Checks for the offline lab, separate from the paper's original experimental results."""
import csv
import json
from pathlib import Path
import pytest
from my_first_check import sensor_ok
from benchmarks.workflows import Case
from lab.guard import inspect_files, satisfies
from lab.model import train, predict
from lab.run import compare
from lab.sensor_csv import load_csv

ROOT = Path(__file__).resolve().parents[1]


def test_repeated_error_is_blocked_but_not_fixed():
    c = compare(Case("sensor", 10, 0, "persistent"))
    assert c["input"][2] == (27, 94) and c["expected"][2] == 2
    for p, r in c["runs"].items():
        assert not r["valid"] and r["receipt"] and r["final"][2] == 3
        assert r["accepted"] == (p in ("select", "full"))
        if p in ("rules", "tree"):
            assert r["flagged"] == [2] and r["checked"] == 10


def test_transient_repair():
    r = compare(Case("sensor", 10, 0, "tool"))["runs"]
    assert r["select"]["accepted"] and not r["select"]["valid"]
    for p in ("full", "rules", "tree"):
        assert r[p]["produced"][2] == 3 and r[p]["final"][2] == 2
        assert r[p]["valid"] and r[p]["accepted"]


@pytest.mark.parametrize("domain", ["sensor", "orders", "stock"])
def test_valid_output_accepted(domain):
    runs = compare(Case(domain, 10, 0, "clean"))["runs"]
    assert all(r["valid"] and r["accepted"] for r in runs.values())
    assert ("tree" in runs) == (domain == "sensor")


def test_boundaries():
    assert sensor_ok(35, 80, 2) and sensor_ok(35.1, 79.9, 1)
    assert not sensor_ok(35, 79, False)
    assert satisfies("orders", (5, 51), 229) and not satisfies("orders", (5, 51), 230)
    assert satisfies("stock", (3, 3), 0) and satisfies("stock", (5, 7), 2)
    assert not satisfies("stock", (5, 3), -2)


def test_structure(tmp_path):
    for i in range(4):
        (tmp_path/f"part-{i}.jsonl").write_text(json.dumps([i, 2])+"\n")
    pairs = [(35,80)] * 4
    assert inspect_files(tmp_path, "sensor", pairs) == (True, [], 4)
    for problem in ("[0, 2]\n[0, 2]\n", "", "[false, 2]", "[1, 2]", "[0, true]", "{"):
        (tmp_path/"part-0.jsonl").write_text(problem)
        assert not inspect_files(tmp_path, "sensor", pairs)[0]


def test_tree_split():
    m = train()
    assert (m["train_count"], m["test_count"]) == (400, 1630)
    assert predict(m["tree"], (27, 94)) == 2
    assert predict(m["tree"], (36, 80)) == 3


def test_csv_is_a_separate_workload():
    c = load_csv(ROOT / "sample_sensor.csv", "clean")
    assert c.inputs()[4] == (35.1, 79.5)
    result = compare(c, use_tree=False)
    assert result["expected"][4] == 1 and "tree" not in result["runs"]
    assert all(r["accepted"] and r["valid"] for r in result["runs"].values())


@pytest.mark.parametrize("bad", ["temperature,h\n20,70", "temperature,humidity\n20,101",
                                  "temperature,humidity\nnan,55", "temperature,humidity\n20,50"])
def test_bad_csv(tmp_path, bad):
    path = tmp_path / "x.csv"
    path.write_text(bad)
    with pytest.raises(ValueError):
        load_csv(path, "clean")


def test_matched_baselines_and_counts():
    def read(name):
        with (ROOT/name).open(newline="", encoding="utf8") as f:
            return list(csv.DictReader(f))
    def keys(row):
        return tuple(row[x] for x in ("domain","steps","seed","fault","cut"))
    base = {(*keys(r), r["policy"]):r for r in read("results/trials.csv")}
    rows = read("lab/trials.csv")
    mapping = {"select":"select_verify","full":"rebuild_verify"}
    seen = set()
    for r in rows:
        if r["policy"] not in mapping:
            continue
        key = (*keys(r),mapping[r["policy"]])
        seen.add(key)
        for f in ("accepted", "valid"):
            assert (r[f] == "True") == (base[key][f] == "1")
        assert r["replay"] == base[key]["prefix_replayed"]
    assert len(seen) == 900 and len(rows) == 1500
    for p,n,bad in [("select",450,90),("full",450,45),("rules",450,0),("tree",150,0)]:
        selected = [r for r in rows if r["policy"] == p]
        assert len(selected) == n
        assert sum(r["accepted"]=="True" and r["valid"]=="False" for r in selected) == bad

