"""VeriSense AI Step 20. Exploratory validation only. Reuse saved Step 19 rankings."""
import argparse,json,re,tempfile
from pathlib import Path
import intel_step18 as sim
from intel_step18 import require,sha
import pandas as pd
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
BUDGETS=(1,2,5,10,20)
METHODS=('random','stale_random','oldest','threshold','ml')
PROFILES=('brief','bursty')

def hybrid(ml,threshold,tie):
    # Equal-weight rank sum. Promote to int before negation or arithmetic.
    total=ml.astype(np.int32)+threshold.astype(np.int32)
    i=np.arange(len(total))
    order=np.lexsort((tie,total,i//100))
    rank=np.empty(len(i),dtype=np.uint8)
    rank[order]=i%100
    return rank

def validate(r,n):
    require(r.shape==(n,) and r.dtype==np.uint8,'Unexpected rank format')
    k=n//100*100
    require(np.all(np.sort(r[:k].reshape(-1,100),axis=1)==np.arange(100)) and
            np.array_equal(np.sort(r[k:]),np.arange(n-k)),'Invalid rank permutation')

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--run19',required=True)
    arg=ap.parse_args().run19
    require(re.fullmatch(r'step19-[A-Za-z0-9_-]+',arg),'Specify the Step 19 run name')
    prev=ROOT/'runs'/arg
    plan=json.loads((prev/'plan.json').read_text())
    require(plan['split']=='validation' and plan['seeds']==list(range(19001,19011)) and
            plan['profiles']==json.loads(json.dumps(sim.PROFILES)) and
            plan['script_sha256']==sha(ROOT/'ml/intel_step19.py'),'Step 19 protocol mismatch')
    src=sim.DATA/'validation.csv.gz'
    require(sha(src)==plan['validation_sha256'],'Validation file changed')
    original=pd.read_csv(prev/'per_seed.csv').set_index(['profile','seed','budget','method'])
    require(original.index.is_unique and len(original)==200,'Incomplete Step 19 results')
    d=pd.read_csv(src,usecols=['timestamp','sensor','segment','temperature','humidity'],parse_dates=['timestamp'])
    n=len(d)
    require(n==282865 and d.timestamp.is_monotonic_increasing and not d.isna().any().any(),'Bad validation file')
    d.sort_values(['sensor','segment','timestamp'],inplace=True)
    first=(d.sensor.diff().ne(0)|d.segment.diff().ne(0)).to_numpy()
    chron=np.argsort(d.index.to_numpy())
    out=Path(tempfile.mkdtemp(prefix='step20-',dir=ROOT/'runs'))
    print('Run folder:',out.relative_to(ROOT))
    lock=dict(step19=arg,model_sha256=plan['model_sha256'],script_sha256=sha(Path(__file__)),
        validation_sha256=plan['validation_sha256'],sim_sha256=sha(Path(sim.__file__)),
        primary_budget=1,budgets=list(BUDGETS),profiles=plan['profiles'],methods=[*METHODS,'hybrid'],
        design='Exploratory validation. Same 10 schedules on one trace. Rank sum with equal weights, ascending, shared random tie keys (seed+100000). Closed chronological batches of 100 across sensors, floor final quota. No profile-dependent selection.',
        validation_seeds=plan['seeds'],proposed_test_seeds=list(range(21001,21011)),
        proposed_test='Keep the Step 9 model and all six policies fixed. Report both profiles separately. Primary comparison hybrid minus threshold and hybrid minus ML at 1 percent. Other budgets descriptive. No tuning on test. Undefined recall when zero errors.')
    (out/'protocol.json').write_text(json.dumps(lock,indent=2))
    rows=[]
    for seed in plan['seeds']:
        tie=np.random.default_rng(seed+100000).permutation(n)
        for p in PROFILES:
            with np.load(prev/f'{p}-{seed}.npz',allow_pickle=False) as saved:
                r={m:saved[m] for m in METHODS}
            r['hybrid']=hybrid(r['ml'],r['threshold'],tie)
            for ranks in r.values(): validate(ranks,n)
            np.save(out/f'{p}-{seed}.npy',r['hybrid'],allow_pickle=False)
    print('20 hybrid rankings saved before grading. No tuning or retraining.')
    truth=sim.alerts(d.temperature.to_numpy(),d.humidity.to_numpy())
    for seed in plan['seeds']:
        u=np.random.default_rng(seed).random(n)
        for p in PROFILES:
            source=sim.cache(first,u,p)
            wrong=(truth[source]!=truth)[chron]
            errors=int(wrong.sum())
            with np.load(prev/f'{p}-{seed}.npz',allow_pickle=False) as saved:
                r={m:saved[m] for m in METHODS}
            r['hybrid']=np.load(out/f'{p}-{seed}.npy',allow_pickle=False)
            for b in BUDGETS:
                quota=np.full(n,b,dtype=np.uint8)
                if n%100: quota[-(n%100):]=(n%100)*b//100
                for method,rank in r.items():
                    selected=rank<quota
                    checks=int(selected.sum())
                    caught=int(selected[wrong].sum())
                    require(checks==n*b//100,'Quota mismatch')
                    if b in (1,20) and method in METHODS:
                        old=original.loc[(p,seed,b,method)]
                        require((checks,errors,caught)==(old.checks,old.errors,old.caught),'Step 19 replay mismatch')
                    rows.append(dict(profile=p,seed=seed,budget=b,method=method,checks=checks,
                        errors=errors,caught=caught,missed=errors-caught,precision=caught/checks,
                        recall=caught/errors if errors else np.nan))
    df=pd.DataFrame(rows)
    df.to_csv(out/'per_seed.csv',index=False)
    s=df.groupby(['profile','budget','method'],sort=False)[['checks','errors','caught','missed']].sum()
    s['pooled_recall']=s.caught/s.errors.replace(0,np.nan)
    s['precision']=s.caught/s.checks
    s.to_csv(out/'summary.csv')
    print('All 200 Step 19 baseline checks reproduced. Pooled hits on repeated schedules.')
    print('Profile Budget Checks/seed Errors Threshold ML Hybrid')
    comparisons=[]
    for (p,b),g in df.groupby(['profile','budget'],sort=False):
        hits=g.pivot(index='seed',columns='method',values='caught')
        e=g.loc[g.method=='ml','errors'].sum()
        totals=hits.sum()
        print(f"{p:7} {b:3}% {n*b//100:10,} {e:6} {totals.threshold:9} {totals.ml:3} {totals.hybrid:6}")
        for base in ('ml','threshold'):
            diff=hits.hybrid-hits[base]
            comparisons.append(dict(profile=p,budget=b,baseline=base,net_hits=diff.sum(),
                 delta_pp=100*diff.sum()/e if e else np.nan,wins=(diff>0).sum(),
                 ties=(diff==0).sum(),losses=(diff<0).sum(),minimum=diff.min(),maximum=diff.max()))
    c=pd.DataFrame(comparisons)
    c.to_csv(out/'paired.csv',index=False)
    print('1% hybrid differences by schedule (counts, descriptive only)')
    print(c.loc[c.budget==1,['profile','baseline','net_hits','wins','ties','losses']].to_string(index=False))
    print('Same validation trace, simulated misses. No test data opened.')
    print('VERISENSE_STEP20_OK')

if __name__=='__main__':
    main()
