"""VeriSense AI 21. Locked temporal test. Run only with your own local Step 9 model."""
import argparse,json,re
from pathlib import Path
import intel_step19 as v
import intel_step20 as h
import intel_step18 as sim
from intel_step18 import sha,require
import numpy as np
import pandas as pd

ROOT=Path(__file__).resolve().parents[1]
def save(path,data):
    tmp=path.with_suffix('.part')
    tmp.write_text(json.dumps(data,indent=2)+'\n')
    tmp.replace(path)

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--run20',required=True)
    name=ap.parse_args().run20
    require(re.fullmatch(r'step20-[\w-]+',name),'Bad Step 20 name')
    runs=ROOT/'runs'
    protocol=runs/name/'protocol.json'
    p=json.loads(protocol.read_text())
    require(re.fullmatch(r'step19-[\w-]+',p['step19']),'Bad Step 19 name')
    plan=runs/p['step19']/'plan.json'
    q=json.loads(plan.read_text())
    seeds=list(range(21001,21011))
    methods=[*h.METHODS,'hybrid']
    require(p['methods']==methods and p['primary_budget']==1 and p['budgets']==list(h.BUDGETS)
        and p['proposed_test_seeds']==seeds and p['profiles']==json.loads(json.dumps(sim.PROFILES))
        and not set(seeds).intersection(q['seeds']),'Protocol mismatch')
    require(sha(Path(v.__file__))==q['script_sha256'] and sha(Path(h.__file__))==p['script_sha256']
        and sha(Path(sim.__file__))==p['sim_sha256'],'Earlier scripts changed')
    meta=json.loads((sim.DATA/'manifest.json').read_text())
    require(meta['raw_sha256']==sim.RAW and meta['outputs']['validation.csv.gz']==p['validation_sha256']==q['validation_sha256'],'Dataset changed')
    src=sim.DATA/'test.csv.gz'
    out=runs/('step21-'+name[7:])
    out.mkdir(exist_ok=True)
    print('Run folder:',out.relative_to(ROOT))
    lock=dict(split='test',step20=name,step19=p['step19'],step9=q['run9'],protocol=p,
              protocol_hash=sha(protocol),plan_hash=sha(plan),script_hash=sha(Path(__file__)),
              test_hash=meta['outputs'][src.name],batch=100,tail='floor',ties='seed+100000')
    if (out/'lock.json').exists():
        require(json.loads((out/'lock.json').read_text())==lock,'Lock mismatch. Preserved run.')
    else:
        save(out/'lock.json',lock)
    complete=out/'complete.json'
    if complete.exists():
        for file,digest in json.loads(complete.read_text()).items():
            require(sha(out/file)==digest,'Saved result changed')
        print('Verified previously completed run.')
        print((out/'report.txt').read_text())
        return
    model,fingerprint=v.a.read_model(q['run9'])
    require(fingerprint==p['model_sha256']==q['model_sha256'],'Model changed')
    print('Locked Step 20 protocol | model',q['run9'],'| 1% primary | no fitting')
    require(sha(src)==lock['test_hash'],'Test hash mismatch')
    d=pd.read_csv(src,usecols=['timestamp','sensor','segment','temperature','humidity'],parse_dates=['timestamp'])
    n=len(d)
    require(n==282866 and d.timestamp.is_monotonic_increasing and not d.isna().any().any()
       and d.timestamp.min()>pd.Timestamp(meta['splits'][1]['last']),'Test boundary mismatch')
    d.sort_values(['sensor','segment','timestamp'],inplace=True)
    first=(d.sensor.diff().ne(0)|d.segment.diff().ne(0)).to_numpy()
    chron=np.argsort(d.index.to_numpy())
    t,rh=d.temperature.to_numpy(),d.humidity.to_numpy()
    ranks={}
    for seed in seeds:
        u=np.random.default_rng(seed).random(n)
        tie=np.random.default_rng(seed+100000).permutation(n)
        for prof in h.PROFILES:
            f=out/f'{prof}-{seed}.npz'
            if not f.exists():
                source=sim.cache(first,u,prof)
                X=v.visible(t,rh,first,source)
                risk=model.predict_proba(v.a.f9.matrix(X,'hist_plus'))[:,1]
                require(np.isfinite(risk).all(),'Invalid model score')
                age=X.cache_age.to_numpy()
                margin=np.minimum(abs(X.seen_a.to_numpy()-35),abs(X.seen_b.to_numpy()-80))
                scores=dict(random=np.zeros(n),stale_random=(age>0).astype(int),oldest=age,
                            threshold=np.where(age>0,-margin,-np.inf),ml=risk)
                rr={k:v.ranks(s[chron],tie).astype(np.uint8) for k,s in scores.items()}
                rr['hybrid']=h.hybrid(rr['ml'],rr['threshold'],tie)
                tmp=out/'writing.npz'
                np.savez(tmp,**rr)
                tmp.replace(f)
            with np.load(f,allow_pickle=False) as saved:
                for method in methods: h.validate(saved[method],n)
            ranks[f.name]=sha(f)
        print(f'  {seed-seeds[0]+1}/10 paired schedules saved')
    frozen=out/'rank_hashes.json'
    if frozen.exists():
        require(json.loads(frozen.read_text())==ranks,'Saved rankings differ')
    else: save(frozen,ranks)
    print('20 ranking files frozen. Beginning offline grading.')
    truth=sim.alerts(t,rh)
    rows=[]
    for seed in seeds:
        u=np.random.default_rng(seed).random(n)
        for prof in h.PROFILES:
            source=sim.cache(first,u,prof)
            wrong=(truth[source]!=truth)[chron]
            errors=int(wrong.sum())
            f=out/f'{prof}-{seed}.npz'
            require(sha(f)==ranks[f.name],'Rank file changed')
            with np.load(f,allow_pickle=False) as saved:
                for method in methods:
                    rank=saved[method]
                    for b in h.BUDGETS:
                        pick=rank<b
                        pick[-(n%100):]=rank[-(n%100):]<((n%100)*b//100)
                        checks=int(pick.sum())
                        require(checks==n*b//100,'Budget mismatch')
                        caught=int(pick[wrong].sum())
                        rows.append(dict(profile=prof,seed=seed,budget=b,method=method,checks=checks,
                            errors=errors,caught=caught,missed=errors-caught,precision=caught/checks,
                            recall=caught/errors if errors else np.nan))
    df=pd.DataFrame(rows)
    df.to_csv(out/'per_seed.csv',index=False)
    g=df.groupby(['profile','budget','method'],sort=False)[['checks','errors','caught','missed']].sum()
    g['pooled_recall']=g.caught/g.errors.replace(0,np.nan)
    g['precision']=g.caught/g.checks
    g.to_csv(out/'summary.csv')
    paired=[]
    lines=[f'Temporal test | {n:,} rows | pooled hits on 10 schedules of ONE trace',
           'Profile Budget Checks/seed Errors  Random Stale Oldest Threshold ML Hybrid']
    for (prof,b),part in df.groupby(['profile','budget'],sort=True):
        hits=part.pivot(index='seed',columns='method',values='caught')
        e=part.loc[part.method=='ml','errors'].sum()
        lines.append(f'{prof:7} {b:3}% {n*b//100:10,} {e:6}  '+' '.join(f'{hits[m].sum():6}' for m in methods))
        for base in ['threshold','ml']:
            delta=hits.hybrid-hits[base]
            paired.append(dict(profile=prof,budget=b,baseline=base,net_hits=delta.sum(),
                delta_pp=100*delta.sum()/e if e else np.nan,wins=(delta>0).sum(),
                ties=(delta==0).sum(),losses=(delta<0).sum()))
    c=pd.DataFrame(paired)
    c.to_csv(out/'paired.csv',index=False)
    lines.extend(['Primary | hybrid minus baseline at 1% (NA if zero errors)',
        c[c.budget==1].to_string(index=False,na_rep='NA',float_format=lambda x:f'{x:+.2f}'),
        'Real readings, simulated refresh failures. No live actions or repairs.','VERISENSE_STEP21_OK'])
    report='\n'.join(lines)
    (out/'report.txt').write_text(report+'\n')
    save(complete,{f.name:sha(f) for f in out.iterdir() if f.is_file()})
    print(report)

if __name__=='__main__':
    main()
