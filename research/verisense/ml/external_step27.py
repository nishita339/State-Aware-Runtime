"""UCI Air Quality external transfer and a local CPU microbenchmark. Linux, Python 3.12."""
from pathlib import Path
import argparse,json,resource,subprocess,sys,platform,tempfile,time,zipfile
import intel_step19 as v
import intel_step20 as h
import intel_step18 as s
import pandas as pd
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
URL="https://archive.ics.uci.edu/static/public/360/air+quality.zip"
SHA="d4a64013fb385288a8a48d9d193ca7079b2e1bbddf6f8d458feb8c08ab2b8a2a"
SEEDS=list(range(27001,27011))
def clean(d):
    z=pd.to_datetime(d.Date+' '+d.Time,format='%d/%m/%Y %H.%M.%S',errors='coerce')
    x=pd.DataFrame(dict(t=z,T=d['T'],RH=d.RH))
    valid=z.notna() & np.isfinite(x['T']) & x['T'].ne(-200) & x.RH.between(0,100)
    x=x.loc[valid & ~z.duplicated(keep=False)].sort_values('t').reset_index(drop=True)
    return x,x.t.diff().ne(pd.Timedelta(hours=1)).to_numpy()

def load():
    folder=ROOT/'data'/'uci_air'
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/'air.zip'
    if not path.exists():
        print('Downloading UCI Air Quality via HTTPS...')
        with tempfile.TemporaryDirectory(dir=folder) as temp:
            f=Path(temp)/'archive'
            subprocess.run(['curl','--disable','-fsSL','--proto','=https','--proto-redir','=https','--retry','3','--max-time','120',URL,'-o',str(f)],check=True)
            s.require(s.sha(f)==SHA,'Unexpected UCI archive')
            f.rename(path)
    s.require(s.sha(path)==SHA,'UCI checksum mismatch')
    with zipfile.ZipFile(path) as z:
        with z.open('AirQualityUCI.csv') as f:
            raw=pd.read_csv(f,sep=';',decimal=',',usecols=['Date','Time','T','RH'])
    return clean(raw)

def threshold(a,b,age,tie):
    return v.ranks(np.where(age>0,-np.minimum(abs(a-35),abs(b-80)),-np.inf),tie)
def ranks(model,x,tie):
    age=x.cache_age.to_numpy()
    risk=model.predict_proba(v.a.f9.matrix(x,'hist_plus'))[:,1]
    s.require(np.isfinite(risk).all(),'Nonfinite scores')
    r=dict(random=v.ranks(np.zeros(len(x)),tie),stale_random=v.ranks((age>0).astype(int),tie),
           oldest=v.ranks(age,tie),threshold=threshold(x.seen_a.to_numpy(),x.seen_b.to_numpy(),age,tie),
           ml=v.ranks(risk,tie))
    r['hybrid']=h.hybrid(r['ml'],r['threshold'],tie)
    return {k:y.astype('uint8') for k,y in r.items()}

def quota(rank,b):
    n=len(rank)
    pick=rank<b
    if n%100: pick[-(n%100):]=rank[-(n%100):]<(n%100)*b//100
    s.require(pick.sum()==n*b//100,'Unequal budget')
    return pick

def perf(model,t,rh,first,out):
    # A separate schedule for profiling. Inputs already in RAM, history features timed separately.
    seed=27999
    src=s.cache(first,np.random.default_rng(seed).random(len(t)),'bursty')
    ties=np.random.default_rng(seed+100000).permutation(len(t))
    x=v.visible(t,rh,first,src)
    full=ranks(model,x,ties)
    records=[]
    def timed(stage,batch,fn):
        cpu=time.process_time_ns()
        start=time.perf_counter_ns()
        result=fn()
        wall=time.perf_counter_ns()-start
        cpu=time.process_time_ns()-cpu
        records.append((stage,batch,wall/1e6,cpu/1e6))
        return result
    for _ in range(3): ranks(model,x.iloc[:100],ties[:100])
    for j in range(10): timed('history_full_trace',j,lambda:v.visible(t,rh,first,src))
    for j in range(len(t)//100):
        sl=slice(j*100,j*100+100)
        part=x.iloc[sl]
        a,b,age=(part[col].to_numpy() for col in ['seen_a','seen_b','cache_age'])
        tie=ties[sl]
        tr=timed('threshold_rank',j,lambda:threshold(a,b,age,tie))
        ml=timed('ml_rank',j,lambda:v.ranks(model.predict_proba(v.a.f9.matrix(part,'hist_plus'))[:,1],tie))
        hy=timed('fusion_only',j,lambda:h.hybrid(ml,tr,tie))
        for key,rr in [('threshold',tr),('ml',ml),('hybrid',hy)]:
            s.require(np.array_equal(rr,full[key][sl]),'Batch and full rankings differ')
        for k in [1,20]:
            chosen=np.flatnonzero(hy<k)+100*j
            candidate=x.candidate.to_numpy()
            timed(f'local_grade_{k}',j,lambda:np.count_nonzero(s.alerts(t[chosen],rh[chosen])!=candidate[chosen]))
    frame=pd.DataFrame(records,columns=['stage','batch','wall_ms','cpu_ms'])
    frame.to_csv(out/'timings.csv',index=False)
    stats=frame.groupby('stage',sort=False).agg(samples=('wall_ms','size'),median_ms=('wall_ms','median'),
        p95_ms=('wall_ms',lambda x:x.quantile(.95)),cpu_median_ms=('cpu_ms','median'))
    stats.to_csv(out/'performance.csv')
    print(stats.round(5).to_string())

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--run9',required=True)
    args=p.parse_args()
    s.controls()
    model,digest=v.a.read_model(args.run9)
    parent=ROOT/'runs'
    parent.mkdir(exist_ok=True)
    out=Path(tempfile.mkdtemp(prefix='step27-',dir=parent))
    print('Run folder:',out.relative_to(ROOT))
    plan=dict(source=URL,archive_sha256=SHA,model_sha256=digest,script_sha256=s.sha(Path(__file__)),
              profiles=s.PROFILES,seeds=SEEDS,primary=1,budgets=h.BUDGETS,methods=[*h.METHODS,'hybrid'],
              protocol='Frozen Step 9. Entire new trace. Reset after any non-hourly gap. Opposite profiles share uniforms. Closed batches of 100 with floor tail. Independent trace, simulated refresh failures.')
    (out/'protocol.json').write_text(json.dumps(plan,indent=2))
    d,first=load()
    t,rh=d['T'].to_numpy(),d.RH.to_numpy()
    n=len(t)
    s.require(n>=100 and first[0],'Invalid trace')
    print(n,'hourly readings |',first.sum(),'segments |',d.t.min(),'to',d.t.max())
    for seed in SEEDS:
        u=np.random.default_rng(seed).random(n)
        tie=np.random.default_rng(seed+100000).permutation(n)
        for profile in h.PROFILES:
            src=s.cache(first,u,profile)
            x=v.visible(t,rh,first,src)
            r=ranks(model,x,tie)
            for rank in r.values(): h.validate(rank,n)
            np.savez(out/f'{profile}-{seed}.npz',**r)
    print('All rankings saved. Grading simulated errors.')
    truth=s.alerts(t,rh)
    rows=[]
    for seed in SEEDS:
        u=np.random.default_rng(seed).random(n)
        for profile in h.PROFILES:
            wrong=truth[s.cache(first,u,profile)]!=truth
            with np.load(out/f'{profile}-{seed}.npz') as f:
                for method in f.files:
                    rank=f[method]
                    for b in h.BUDGETS:
                        pick=quota(rank,b)
                        rows.append([profile,seed,b,method,int(pick.sum()),int(wrong.sum()),int(wrong[pick].sum())])
    df=pd.DataFrame(rows,columns=['profile','seed','budget','method','checks','errors','caught'])
    s.require(len(df)==600,'Missing evaluation rows')
    df.to_csv(out/'per_seed.csv',index=False)
    g=df.groupby(['profile','budget','method'],sort=False)[['checks','errors','caught']].sum()
    g['recall_pct']=100*g.caught/g.errors.replace(0,np.nan)
    g['precision_pct']=100*g.caught/g.checks
    g.to_csv(out/'summary.csv')
    print('Primary 1% | totals pooled over 10 schedules on ONE trace')
    print(g.xs(1,level='budget').round(2).to_string())
    perf(model,t,rh,first,out)
    env=dict(rows=n,segments=int(first.sum()),first=str(d.t.min()),last=str(d.t.max()),python=platform.python_version(),
             numpy=np.__version__,sklearn=v.a.sklearn.__version__,platform=platform.system(),peak_process_rss_mib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024)
    (out/'environment.json').write_text(json.dumps(env,indent=2))
    print('Peak RSS whole Python process (MiB):',round(env['peak_process_rss_mib'],1))
    print('Offline only. Local lookup timings exclude network and storage latency.')
    print('VERISENSE_STEP27_OK')
if __name__=='__main__': main()
