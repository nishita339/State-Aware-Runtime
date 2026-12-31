#!/usr/bin/env python3
"""VeriSense AI Step 14. Frozen synthetic holdout evaluation. No refitting or network.

Use --run9 with your own locally trained Step 9 model. Do not load a downloaded
joblib. Optional --validation checks the code on development data instead.
The test evaluation writes a plan before scoring. Repeat calls verify and
display the completed result without running the test a second time.
"""
import argparse
from collections import Counter
import datetime as dt
import fcntl
import hashlib
import json
import logging
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

ML = Path(__file__).resolve().parent
ROOT = ML.parent
sys.path[:0] = [str(ML), str(ROOT/"src"), str(ROOT)]
import adaptive_step12 as a
import numpy as np
import pandas as pd
from benchmarks.workflows import StreamTool
from lab.guard import satisfies

g, train = a.f7, a.f9.base
DATA = ML/"step7_v1"
SEED = 1407229
DOMAINS = ("sensor", "orders", "stock")
LAYOUTS = ("mixed", "within")
METHODS = ("random_fixed", "age_fixed", "age_adaptive", "lookup_fixed",
           "lookup_adaptive", "ml_fixed", "ml_adaptive")
PROTOCOL = {
    "version":1, "policy":"Step 9 hist_plus. No refit. Grouped Step 7 sensor, orders and stock.",
    "primary":"mixed, ml_adaptive minus ml_fixed, micro recall difference in percentage points",
    "fixed":"10 of 50 per run", "adaptive":"5 through 15 per run. 60 per 6 runs.",
    "mixed":"Match lexicographic workflow ranks across domains. Both profiles stay together.",
    "within":"Secondary. Triples of consecutive sorted workflows in each domain, paired profiles.",
    "lookup":"Train-only (errors+1)/(rows+2) by domain and cache age capped at 4.",
    "seed":SEED, "paired_bootstrap":"10000 complete-window resamples, 2.5 and 97.5 percentiles, seed 1407230",
    "repair":"Historical recomputation on mixed ML adaptive flags only. Offline simulation.",
    "local_protocol_sha256":"8fc7f33bcaf98358fc3e9159c51b8b15346d775a5cf1b0e0aebd7a130e31e3a0"
}
check = a.require


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def save(p,x):
    with p.open("x",encoding="utf-8") as f:
        json.dump(x,f,indent=2,allow_nan=False)
        f.write("\n")


def csv(p,x):
    x.to_csv(p,index=False,float_format="%.17g",mode="x",lineterminator="\n")


def schema(meta,x,split):
    keys = [(name,profile,i) for _,_,name,s in g.groups() if s==split
            for profile in g.PROFILES for i in range(g.STEPS)]
    check(list(meta.columns)==["workflow_id","profile","event"] and
          list(meta.itertuples(index=False,name=None))==keys, "Keys or original event order changed")
    check(len(x)==len(keys)==4500 and list(x)==list(g.FEATURES)==train.FEATURES, "Wrong input schema")
    check(np.isfinite(x.to_numpy()).all() and x.cache_age.ge(0).all(),"Bad input")
    meta=meta.copy()
    meta["domain"]=meta.workflow_id.str.split("-").str[0]
    for d in DOMAINS:
        check(np.array_equal(x["is_"+d],(meta.domain==d).astype(int)), "Domain mismatch")
    return meta


def windows(meta,layout):
    check(layout in LAYOUTS,"Unknown layout")
    by_domain=[sorted(meta.loc[meta.domain==d,"workflow_id"].unique()) for d in DOMAINS]
    check(all(len(v)==15 for v in by_domain),"Need 15 sources per domain")
    bundles=(list(zip(*by_domain)) if layout=="mixed" else
             [v[i:i+3] for v in by_domain for i in range(0,15,3)])
    groups=meta.groupby(["workflow_id","profile"]).indices
    idx=np.array([[groups[name,profile] for name in win for profile in g.PROFILES] for win in bundles])
    check(idx.shape==(15,6,50) and np.array_equal(np.sort(idx.ravel()),np.arange(4500)),"Invalid windows")
    return idx


def lookup_fit(x,y,meta):
    counts=Counter()
    hits=Counter()
    for d,age,bad in zip(meta.domain,x.cache_age,y,strict=True):
        key=(d,min(int(age),4))
        counts[key]+=1
        hits[key]+=int(bad)
    return {(d,i):(hits[d,i]+1)/(counts[d,i]+2) for d in DOMAINS for i in range(5)}


def make_plan(x,meta,risk,table):
    rng=np.random.default_rng(SEED)
    keys=rng.permutation(len(x))
    scores={"random":rng.random(len(x)), "age":x.cache_age.to_numpy(),
            "lookup":np.array([table[d,min(int(v),4)] for d,v in zip(meta.domain,x.cache_age,strict=True)]),
            "ml":risk}
    plan=meta.copy()
    plan["candidate"]=x.candidate
    plan["tie"]=keys
    for name,s in scores.items():
        plan[name+"_score"]=s
    for layout in LAYOUTS:
        blocks=windows(meta,layout)
        ids=np.full(len(x),-1,dtype=int)
        for w,ix in enumerate(blocks):
            ids[ix]=w
        plan[layout+"_window"]=ids
        for name in METHODS:
            method,kind=name.split("_")
            low,high=(10,10) if kind=="fixed" else (5,15)
            picks=np.zeros(len(x),dtype=np.int8)
            for ix in blocks:
                pick=a.allocate(scores[method][ix],keys[ix],low,high).reshape(6,50)
                check(pick.sum()==60 and np.all((pick.sum(1)>=low)&(pick.sum(1)<=high)),"Budget changed")
                picks[ix]=pick
            check(picks.sum()==900,"Not 900 selections")
            if layout=="within" and kind=="fixed":
                check(np.array_equal(plan["mixed_"+name],picks),"Fixed quota depends on window")
            plan[layout+"_"+name]=picks
    return plan


def freeze(dirname, split, run9, model, identity):
    xtr,ytr,mtr=train.load("train")
    other="validation" if split=="test" else None
    ids=set(mtr.workflow_id)
    if other:
        val=set(pd.read_csv(DATA/"groups_validation.csv").workflow_id)
        check(ids.isdisjoint(val) and len(val)==45, "Training and validation overlap")
        ids |= val
    x=pd.read_csv(DATA/f"X_{split}.csv")
    meta=schema(pd.read_csv(DATA/f"groups_{split}.csv"),x,split)
    check(ids.isdisjoint(meta.workflow_id),"Workflow leakage")
    matrix=a.f9.matrix(x,"hist_plus")
    check(list(matrix)==list(model.feature_names_in_),"Model input order changed")
    risk=model.predict_proba(matrix)[:,1]
    check(np.isfinite(risk).all() and np.all((risk>=0)&(risk<=1)), "Bad risk scores")
    table=lookup_fit(xtr,ytr,mtr)
    plan=make_plan(x,meta,risk,table)
    data=plan.to_csv(index=False,float_format="%.17g",lineterminator="\n").encode("utf-8")
    name=dirname/"plan.csv"
    if name.exists():
        check(name.read_bytes()==data,"Existing predictions differ. Kept the original plan.")
    else:
        with name.open("xb") as f:
            f.write(data)
    frozen=dict(protocol=PROTOCOL,run9=run9,split=split,identity=identity,selection_sha256=sha(name),
                rates={f"{d}_age_{k}":value for (d,k),value in table.items()})
    manifest=dirname/"frozen.json"
    if manifest.exists():
        check(json.loads(manifest.read_text())==frozen,"Frozen inputs differ. Kept the original plan.")
    else:
        save(manifest,frozen)
    print(f"Frozen 7 policies in both layouts before reading {split} labels.")
    print("Workflow overlap: 0 | 45 workflows | 90 runs | 4,500 rows | 900 checks per policy")
    return x,plan,frozen


def truth_after_freeze(x,plan):
    """Validate the whole trace against Step 7 after all masks are fixed."""
    readings=[None]*len(plan)
    for (workflow,profile),ii in plan.groupby(["workflow_id","profile"]).indices.items():
        domain=workflow.split("-")[0]
        actual=tuple(g.stream(domain,workflow))
        delivered=tuple(g.observe(actual,workflow,profile))
        generated=np.asarray(list(g.encode_history(domain,delivered,x.candidate.to_numpy()[ii].tolist())))
        check(np.array_equal(generated,x.to_numpy()[ii]), "Saved X or source generator changed")
        for i,(pair,_),current in zip(ii,delivered,actual,strict=True):
            check(satisfies(domain,pair,int(x.candidate.iat[i])), "Candidate inconsistent with cached values")
            readings[i]=current
    return readings


def reference_code(domain,pair):
    v,w=pair
    if domain=="sensor":
        return int(v>35)+2*int(w>=80)
    if domain=="orders":
        total=v*w
        return total if v<5 else total-(total+9)//10
    check(domain=="stock","Unexpected task")
    return max(0,w-v)


def correct_flags(plan,x,readings):
    """Post-selection simulation. Recompute only selected, failed items."""
    original=plan.candidate.to_numpy(dtype=int)
    final=original.copy()
    chosen=plan.mixed_ml_adaptive.to_numpy().astype(bool)
    flagged=np.zeros(len(plan),dtype=bool)
    for (name,profile),ix in plan.groupby(["workflow_id","profile"]).indices.items():
        domain=name.split("-")[0]
        pairs=list(zip(x.seen_a.to_numpy()[ix].tolist(),x.seen_b.to_numpy()[ix].tolist()))
        for k,i in enumerate(ix):
            if chosen[i] and not satisfies(domain,readings[i],int(original[i])):
                flagged[i]=True
                pairs[k]=readings[i]
        if not flagged[ix].any():
            continue
        with TemporaryDirectory(prefix="verisense14-") as tmp:
            case=g.VisibleCase(domain,50,0,"clean",tuple(pairs))
            tool=StreamTool(case,"select",Path(tmp),name)
            for k,i in enumerate(ix):
                if flagged[i]:
                    new=tool.produce(k)
                    check(satisfies(domain,readings[i],new),"Replacement failed guard")
                    final[i]=new
    check(np.array_equal(final!=original,flagged), "Unexpected edits")
    return final,flagged


def evaluate(plan,y,output):
    records=[]
    per_window=[]
    intervals=[]
    for layout in LAYOUTS:
        ids=plan[layout+"_window"].to_numpy()
        nwin=np.bincount(ids,weights=y).astype(int)
        hits={}
        groups=[("overall",np.ones(len(y),dtype=bool))]
        for col in ("domain","profile"):
            groups.extend((v,plan[col].to_numpy()==v) for v in sorted(plan[col].unique()))
        for name in METHODS:
            pick=plan[layout+"_"+name].to_numpy().astype(bool)
            hits[name]=np.bincount(ids,weights=pick*y).astype(int)
            for subset,mask in groups:
                checks=int((pick&mask).sum())
                total=int(y[mask].sum())
                found=int(y[pick&mask].sum())
                records.append(dict(layout=layout,method=name,subset=subset,checks=checks,
                                    errors=total,caught=found,missed=total-found,
                                    precision=found/checks if checks else None,
                                    recall=found/total if total else None))
        for k,n in enumerate(nwin):
            per_window.append(dict(layout=layout,window=k,errors=int(n),
                              **{m:int(v[k]) for m,v in hits.items()}))
        draw=np.random.default_rng(SEED+1).integers(0,15,size=(10000,15))
        denom=nwin[draw].sum(axis=1)
        ok=denom>0
        for base in ("ml_fixed","age_adaptive","lookup_adaptive"):
            delta=hits["ml_adaptive"]-hits[base]
            stats=100*delta[draw].sum(axis=1)[ok]/denom[ok]
            low,high=np.percentile(stats,[2.5,97.5])
            active=plan[layout+"_ml_adaptive"].to_numpy().astype(bool)
            control=plan[layout+"_"+base].to_numpy().astype(bool)
            intervals.append(dict(layout=layout,baseline=base,primary=(base=="ml_fixed" and layout=="mixed"),
                gained=int(y[active&~control].sum()),lost=int(y[control&~active].sum()),
                net=int(delta.sum()),delta_pp=float(100*delta.sum()/y.sum()),
                low95_pp=float(low),high95_pp=float(high),valid_draws=int(ok.sum()),
                wins=int((delta>0).sum()),ties=int((delta==0).sum()),losses=int((delta<0).sum())))
    csv(output/"metrics.csv",pd.DataFrame(records))
    csv(output/"paired.csv",pd.DataFrame(intervals))
    csv(output/"window_hits.csv",pd.DataFrame(per_window))
    return records,intervals


def report(info):
    print(f"\n{info['split'].upper()} | mixed windows | {info['errors']} errors in 4,500 rows")
    print(f"{'Method':20} {'Checks':>6} {'Caught':>7} {'Missed':>7} {'Recall':>9}")
    for r in info["overall"]:
        if r["layout"]=="mixed":
            print(f"{r['method']:20} {r['checks']:6} {r['caught']:7} {r['missed']:7} {r['recall']:9.2%}")
    for row in info["contrasts"]:
        if row["baseline"]=="ml_fixed":
            print(f"{row['layout']:8} ML adaptive vs fixed: {row['net']:+d} errors, "
                  f"{row['delta_pp']:+.2f} pp (95% interval {row['low95_pp']:+.2f} to {row['high95_pp']:+.2f})")
    print("Mixed windows by domain | ML fixed -> ML adaptive")
    for d in info["domains"]:
        print(f"  {d['domain']:7} checks {d['fixed_checks']} -> {d['adaptive_checks']}"
              f" | caught {d['fixed_hits']} -> {d['adaptive_hits']} of {d['errors']}")
    print("Offline repair simulation | historical lookups: {lookups} | fixed: {fixed} | new: {new} | left: {remaining}".format(**info["repair"]))
    print("Synthetic benchmark only. No new LLM calls, live actions or model fitting.")


def benchmark(run9,split,folder):
    # Validate unchanged development data, source code, and predictor metadata.
    ref=ML/"step9"/run9
    check(isinstance(run9,str) and run9.startswith("run-") and Path(run9).name==run9, "Bad run name")
    meta=json.loads((ref/"run.json").read_text())
    for subset in ("train","validation"):
        for key in ("X","y","groups"):
            name=f"{key}_{subset}.csv"
            check(sha(DATA/name)==meta["data_fingerprints"][name], f"{name} differs from Step 9")
    model_path=ref/"chosen_model.joblib"
    identity={str(p.relative_to(ROOT)):sha(p) for p in
        [Path(__file__).resolve(),ML/"adaptive_step12.py",ML/"feature_study.py",ML/"build_features.py",
         ML/"train_risk.py",ROOT/"lab/guard.py",ROOT/"benchmarks/workflows.py",ROOT/"my_first_check.py",
         ref/"run.json",model_path,DATA/f"groups_{split}.csv",DATA/f"X_{split}.csv"]}
    out=folder/"results"
    target=DATA/f"y_{split}.csv"
    if out.exists():
        info=json.loads((out/"summary.json").read_text())
        check(identity==info["identity"] and sha(target)==info["target_sha256"]
              and sha(folder/"plan.csv")==info["plan_sha256"]
              and sha(folder/"frozen.json")==info["freeze_sha256"],"Inputs changed. Existing results preserved.")
        for n,h in info["output_sha256"].items():
            check(sha(out/n)==h, f"Saved output {n} changed. No overwrite.")
        print("Saved results verified. Reusing the existing evaluation.")
        return info
    model,fingerprint=a.read_model(run9)
    check(fingerprint==identity[str(model_path.relative_to(ROOT))],"Model changed while loading")
    print(f"Step 9 model: {run9} | {model.n_features_in_} features | no retraining")
    x,plan,frozen=freeze(folder,split,run9,model,identity)
    readings=truth_after_freeze(x,plan)
    with TemporaryDirectory(dir=folder,prefix=".grading-") as tmp:
        work=Path(tmp)/"results"
        work.mkdir()
        final,flags=correct_flags(plan,x,readings)
        repairs=plan[["workflow_id","profile","event","domain","candidate"]].copy()
        repairs["checked"]=plan.mixed_ml_adaptive
        repairs["flagged"]=flags.astype(int)
        repairs["after"]=final
        csv(work/"repair_simulation.csv",repairs)
        # The first access to the held-out label file on a new test evaluation.
        targets=pd.read_csv(target)
        check(list(targets)==["initial_error"] and len(targets)==len(plan)
              and set(targets.initial_error)=={0,1},"Invalid target table")
        y=targets.initial_error.to_numpy(dtype=int)
        expected=np.asarray([reference_code(d,p) for d,p in zip(plan.domain,readings,strict=True)])
        check(np.array_equal(y,(expected!=x.candidate.to_numpy()).astype(int)), "Ground truth alignment failed")
        check(np.array_equal(flags,y.astype(bool)&plan.mixed_ml_adaptive.to_numpy().astype(bool)),
              "Selected flags and held-out labels disagree")
        remaining=(final!=expected)
        repair=dict(lookups=int(flags.sum()),fixed=int(((y==1)&~remaining).sum()),
                    new=int(((y==0)&remaining).sum()),remaining=int(remaining.sum()))
        check(sha(folder/"plan.csv")==frozen["selection_sha256"],"Plan changed while grading")
        records,intervals=evaluate(plan,y,work)
        domains=[]
        for d in DOMAINS:
            rows={r["method"]:r for r in records if r["layout"]=="mixed" and r["subset"]==d}
            fixed,flex=rows["ml_fixed"],rows["ml_adaptive"]
            domains.append(dict(domain=d,errors=fixed["errors"],fixed_checks=fixed["checks"],
                   adaptive_checks=flex["checks"],fixed_hits=fixed["caught"],adaptive_hits=flex["caught"]))
        info=dict(split=split,run9=run9,errors=int(y.sum()),rows=len(y),repair=repair,
                  overall=[r for r in records if r["subset"]=="overall"],domains=domains,
                  contrasts=intervals,identity=identity,plan_sha256=frozen["selection_sha256"],
                  freeze_sha256=sha(folder/"frozen.json"),target_sha256=sha(target),
                  output_sha256={p.name:sha(p) for p in work.glob("*.csv")},
                  completed_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                  sklearn=a.sklearn.__version__,numpy=np.__version__,pandas=pd.__version__,
                  limitations=["Synthetic and in-distribution. Closed-window allocation.",
                               "Only 15 clusters, with paired brief/bursty profiles kept together.",
                               "The repair simulation assumes exact historical inputs at a separate cost."])
        save(work/"summary.json",info)
        work.rename(out)
        return info


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run9",required=True,help="Your own trusted Step 9 run folder name")
    parser.add_argument("--validation",action="store_true",help="Use development data instead of the test split")
    args=parser.parse_args()
    check(Path(args.run9).name==args.run9 and args.run9.startswith("run-"),"Invalid run name")
    split="validation" if args.validation else "test"
    logging.getLogger("state_aware_runtime").setLevel(logging.ERROR)
    folder=ROOT/"runs"/f"step14-{split}-{args.run9}"
    folder.mkdir(parents=True,exist_ok=True)
    with (folder/".lock").open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        info=benchmark(args.run9,split,folder)
    report(info)
    print("Saved:",folder.relative_to(ROOT))
    print("VERISENSE_STEP14_VALIDATION_OK" if args.validation else "VERISENSE_STEP14_OK")


if __name__=="__main__":
    try:
        main()
    except (OSError,KeyError,ValueError,RuntimeError,TypeError) as exc:
        sys.exit(f"STEP14_ERROR: {exc}")

