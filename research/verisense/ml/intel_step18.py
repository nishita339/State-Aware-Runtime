"""VeriSense AI Step 18. Offline cache simulation on Step 17 train only.
Run from VeriSense-Recovery with python ml/intel_step18.py. No network or GPU.
"""
from pathlib import Path
import json, tempfile, hashlib
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data/intel_lab/v1"
PROFILES = {"clean": (0.,0.), "brief": (.24,.24), "bursty": (.17,.72)}
SEEDS = tuple(range(18001,18011))
RAW = "d99288c8f406ca6604d359ceaa0d8adfffa79e7095061a1e27dc4399f48c7225"

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def alerts(t,h):
    return (t>35).astype(np.int8)+2*(h>=80).astype(np.int8)

def cache(first,u,profile):
    """Sorted by sensor, segment, timestamp. No readings enter the failure process."""
    start,cont=PROFILES[profile]
    idx=np.arange(len(u),dtype=np.int32)
    # u below start forces a miss, u >= cont forces a refresh.
    # In the middle interval the preceding state persists.
    decisive=first | (u<start) | (u>=cont)
    last=np.maximum.accumulate(np.where(decisive,idx,0))
    miss=((u<start)&~first)[last]
    return np.maximum.accumulate(np.where(miss,0,idx))

def controls():
    u=np.array([0.,.1,.5,.72,.17,.05,.01,.2])
    first=np.array([1,0,0,0,0,0,1,0],bool)
    require(alerts(np.array([35.,35.01,35.,36.]),np.array([79.,79.,80.,80.])).tolist()==[0,1,2,3],"Rule")
    for p,(a,b) in PROFILES.items():
        expected=[]
        for i,x in enumerate(u):
            missed=not first[i] and x<(b if expected[-1]!=i-1 else a)
            expected.append(expected[-1] if missed else i)
        require(cache(first,u,p).tolist()==expected,"Sequential cache mismatch")
        require(cache(first[:5],u[:5],p).tolist()==expected[:5],"Future dependency")
    require(cache(first,u,"bursty").tolist()==[0,0,0,3,4,4,6,7],"Reset")

def main():
    controls()
    manifest=json.loads((DATA/"manifest.json").read_text())
    src=DATA/"train.csv.gz"
    require(manifest["raw_sha256"]==RAW and sha(src)==manifest["outputs"][src.name],"Check Step 17 input")
    d=pd.read_csv(src,usecols=["timestamp","sensor","segment","epoch","temperature","humidity"],parse_dates=["timestamp"])
    require(len(d)==1320039 and not d.isna().any().any(),"Unexpected training data")
    d.sort_values(["sensor","segment","timestamp"],inplace=True)
    row=d.index.to_numpy(dtype=np.int32)
    sensor=d.sensor.to_numpy()
    seg=d.segment.to_numpy()
    first=np.r_[True,(sensor[1:]!=sensor[:-1]) | (seg[1:]!=seg[:-1])]
    gaps=np.diff(d.timestamp.to_numpy())/np.timedelta64(1,"s")
    require(np.all(first[1:] | ((gaps>0)&(gaps<=90)&(np.diff(d.epoch)==1))),"Broken segment")
    n=len(d)
    idx=np.arange(n,dtype=np.int32)
    truth=alerts(d.temperature.to_numpy(),d.humidity.to_numpy())
    transitions=~first & (truth!=np.roll(truth,1))
    require(transitions.sum()==90 and np.count_nonzero(~first)==902856,"Training counts changed")
    parent=ROOT/"runs"
    parent.mkdir(exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix="step18-",dir=parent))
    print("Run folder:",out.relative_to(ROOT))
    print(f"Training only | {n:,} readings | {first.sum():,} segments | {transitions.sum()} alert changes")
    print("10 paired failure schedules on the same readings. Clean control once.")
    records=[]
    for seed in SEEDS:
        u=np.random.default_rng(seed).random(n)
        for p in PROFILES:
            if p=="clean" and seed!=SEEDS[0]:
                continue
            source=cache(first,u,p)
            age=idx-source
            stale=age>0
            require(np.all((age>=0)&(sensor[source]==sensor)&(seg[source]==seg)) and not stale[first].any(),"Cache crossed boundary")
            candidate=truth[source]
            wrong=candidate!=truth
            require(not (wrong&~stale).any(),"Fresh error")
            if p=="clean":
                require(not stale.any() and not wrong.any(),"Clean control failed")
            onset=wrong & ~np.roll(wrong,1)
            rec=dict(profile=p,seed=seed,rows=n,eligible=int((~first).sum()),stale=int(stale.sum()),
                     stale_correct=int((stale&~wrong).sum()),wrong=int(wrong.sum()),
                     missed_heat=int(((candidate==0)&(truth==1)).sum()),
                     false_heat=int(((candidate==1)&(truth==0)).sum()),
                     episodes=int(onset.sum()),affected_sensors=int(np.unique(sensor[wrong]).size))
            require(rec["wrong"]==rec["missed_heat"]+rec["false_heat"],"Unexpected humidity alert")
            records.append(rec)
            if seed==SEEDS[0]:
                print(f"{p:8} seed {seed} | stale {rec['stale']:,} | wrong {rec['wrong']} | error episodes {rec['episodes']}")
                if p!="clean":
                    # Zero-based row IDs refer to the original global order in train.csv.gz.
                    np.savez_compressed(out/(p+"_visible.npz"),row_id=row,cache_row_id=row[source],
                        cache_age=age,candidate=candidate,seen_a=d.temperature.to_numpy()[source],
                        seen_b=d.humidity.to_numpy()[source])
                    np.savez_compressed(out/(p+"_audit.npz"),row_id=row,expected=truth,wrong=wrong)
                    example=d.loc[row[wrong],["timestamp","sensor","segment"]].copy()
                    example["cache_row_id"]=row[source[wrong]]
                    example["candidate"]=candidate[wrong]
                    example["expected"]=truth[wrong]
                    example.to_csv(out/(p+"_errors.csv"),index_label="row_id")
    report=pd.DataFrame(records)
    report.to_csv(out/"schedules.csv",index=False)
    for p in ["brief","bursty"]:
        x=report.loc[report.profile==p,"wrong"]
        print(f"{p:8} wrong outputs across seeds | median {x.median():g} | range {x.min()} to {x.max()}")
    config=dict(step=18,split="train",source=manifest["source"],credit=manifest["credit"],
        train_sha256=sha(src),script_sha256=sha(Path(__file__)),numpy=np.__version__,pandas=pd.__version__,
        profiles_start_continue=PROFILES,seeds=SEEDS,saved_trace_seed=SEEDS[0],
        notes=["Step 7 failure probabilities. Same uniforms across profiles per seed. First reading always fresh.",
               "Sort by sensor, segment and timestamp. IDs are zero-based in original train CSV. Age in ticks.",
               "Visible files contain only cached observations plus alignment IDs. Never train on IDs or audit columns.",
               "Expected is the rule on current logged readings, not an independent physical ground truth.",
               "Missed heat and false heat count rows. Episodes count contiguous wrong runs within segments.",
               "Repeated simulations on one trace. No independent replication or model evaluation."],
        files={f.name:sha(f) for f in out.iterdir()})
    (out/"manifest.json").write_text(json.dumps(config,indent=2)+"\n")
    print("Saved schedules.csv, first-seed visible traces, separate audit labels and error examples.")
    print("No validation/test data loaded. No model fitting, checking or repair.")
    print("VERISENSE_STEP18_OK")

if __name__=="__main__":
    main()
