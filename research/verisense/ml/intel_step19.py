"""Validation-only offline transfer study. Use only your own trusted Step 9 run."""
import argparse,json,tempfile,re
from pathlib import Path
import adaptive_step12 as a
import intel_step18 as sim
import numpy as np
import pandas as pd
from intel_step18 import require,sha,alerts

ROOT=Path(__file__).resolve().parents[1]
BUDGETS=(1,20)
SEEDS=range(19001,19011)

def visible(t,h,first,src):
    i=np.arange(len(t))
    age=i-src
    x,y=t[src],h[src]
    code=alerts(x,y)
    start=np.maximum.accumulate(np.where(first,i,0))
    def rolling(v):
        c=np.r_[0,v.cumsum()]
        return c[i+1]-c[np.maximum(start,i-4)]
    def jump(z):
        return np.where(first,0.,np.abs(z-np.roll(z,1)))[src]
    changed=(x!=np.roll(x,1))|(y!=np.roll(y,1))
    data=[1,0,0,age,x,y,code,jump(x),jump(y),rolling(age>0),
          rolling(~first&changed),rolling(~first&(code!=np.roll(code,1)))]
    return pd.DataFrame(dict(zip(a.f7.FEATURES,data,strict=True)))

def ranks(score,tie):
    # Input in chronological order. Rank within closed 100-output batches.
    idx=np.arange(len(score))
    order=np.lexsort((tie,-score,idx//100))
    rank=np.empty_like(idx)
    rank[order]=idx%100
    return rank

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--run9",required=True)
    parser.add_argument("--run18",required=True)
    args=parser.parse_args()
    require(re.fullmatch(r"step18-[\w-]+",args.run18),"Bad run name")
    prior=ROOT/"runs"/args.run18
    m=json.loads((prior/"manifest.json").read_text())
    info=json.loads((sim.DATA/"manifest.json").read_text())
    require(m["split"]=="train" and m["train_sha256"]==info["outputs"]["train.csv.gz"] and
            sha(Path(sim.__file__))==m["script_sha256"] and sha(prior/"schedules.csv")==m["files"]["schedules.csv"],"Step 18 mismatch")
    sim.controls()
    model,fingerprint=a.read_model(args.run9)
    path=sim.DATA/"validation.csv.gz"
    require(sha(path)==info["outputs"][path.name],"Validation file changed")
    d=pd.read_csv(path,usecols=["sensor","segment","temperature","humidity","timestamp"],parse_dates=["timestamp"])
    n=len(d)
    require(n==282865 and d.timestamp.is_monotonic_increasing and not d.isna().any().any(),"Bad validation split")
    d.sort_values(["sensor","segment","timestamp"],inplace=True)
    first=(d.sensor.diff().ne(0)|d.segment.diff().ne(0)).to_numpy()
    t,h=d.temperature.to_numpy(),d.humidity.to_numpy()
    chron=np.argsort(d.index.to_numpy())
    out=Path(tempfile.mkdtemp(prefix="step19-",dir=ROOT/"runs"))
    print("Run folder:",out.relative_to(ROOT))
    plan=dict(split="validation",run9=args.run9,run18=args.run18,model_sha256=fingerprint,
              validation_sha256=sha(path),script_sha256=sha(Path(__file__)),seeds=list(SEEDS),
              profiles=sim.PROFILES,budgets_per_100=BUDGETS,primary=1,
              protocol="Closed chronological batches across sensors. Floor last quota. Shared random ties. Step 9 margins unchanged. Threshold baseline ranks stale first by distance to 35 C or 80 RH in native units. No retraining. Same trace across schedules.")
    (out/"plan.json").write_text(json.dumps(plan,indent=2))
    print(f"Frozen Step 9 model | {n:,} validation rows | 10 paired schedules")
    rows=[]
    for seed in SEEDS:
        u=np.random.default_rng(seed).random(n)
        tie=np.random.default_rng(seed+100000).permutation(n)
        for profile in ("brief","bursty"):
            src=sim.cache(first,u,profile)
            X=visible(t,h,first,src)
            if seed==SEEDS.start:
                part=visible(t[:1024],h[:1024],first[:1024],src[:1024])
                pd.testing.assert_frame_equal(X.iloc[:1024],part)
            scores=model.predict_proba(a.f9.matrix(X,"hist_plus"))[:,1]
            require(np.isfinite(scores).all(),"Nonfinite score")
            age=X.cache_age.to_numpy()
            margin=np.minimum(abs(X.seen_a.to_numpy()-35),abs(X.seen_b.to_numpy()-80))
            methods=dict(random=np.zeros(n),stale_random=(age>0).astype(int),oldest=age,
                         threshold=np.where(age>0,-margin,-np.inf),ml=scores)
            rank={k:ranks(v[chron],tie) for k,v in methods.items()}
            np.savez_compressed(out/f"{profile}-{seed}.npz",**{k:v.astype('uint8') for k,v in rank.items()})
            # Decisions saved before computing the grading target.
            wrong=(X.candidate.to_numpy()!=alerts(t,h))[chron]
            require(not np.any(wrong&(age[chron]==0)),"Fresh error")
            errors=int(wrong.sum())
            for b in BUDGETS:
                quota=np.full(n,b)
                if n%100: quota[-(n%100):]=b*(n%100)//100
                for name,r in rank.items():
                    selected=r<quota
                    checks=int(selected.sum())
                    require(checks==n*b//100,"Unequal checks")
                    caught=int(wrong[selected].sum())
                    rows.append(dict(profile=profile,seed=seed,budget=b,method=name,checks=checks,
                          errors=errors,caught=caught,missed=errors-caught,precision=caught/checks,
                          recall=caught/errors if errors else np.nan))
        print(f"  {seed-SEEDS.start+1}/10 paired schedules graded")
    df=pd.DataFrame(rows)
    df.to_csv(out/"per_seed.csv",index=False)
    summary=df.groupby(["profile","budget","method"],sort=False).agg(checks_each=("checks","first"),
            errors=("errors","sum"),caught=("caught","sum"),checks=("checks","sum"),nonempty=("recall","count"))
    summary["pooled_recall"]=summary.caught/summary.errors.replace(0,np.nan)
    summary["precision"]=summary.caught/summary.checks
    summary.to_csv(out/"summary.csv")
    print("Pooled simulated errors across 10 schedules on ONE trace. NA = no errors.")
    print("Profile  Budget Checks/seed Errors | random stale_random oldest threshold ML (recall)")
    for (p,b),g in summary.groupby(level=[0,1],sort=False):
        print(f"{p:7} {b:3}% {g.checks_each.iloc[0]:10,} {g.errors.iloc[0]:6} |",
            " ".join("NA" if pd.isna(v) else f"{v:.2%}" for v in g.pooled_recall))
    print("Offline validation only. No test data, retraining, live actions or repairs.")
    print("VERISENSE_STEP19_OK")

if __name__=="__main__":
    main()
