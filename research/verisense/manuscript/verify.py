"""Run python verify.py with NumPy to check the manuscript evidence tables."""
from pathlib import Path
import csv,numpy as np
base=Path(__file__).resolve().parent
def load(n):
    with (base/'evidence'/n).open() as f: return list(csv.DictReader(f))
rows=load('per_seed.csv')
assert len(rows)==600
def group(p,b,m):
    d=[r for r in rows if r['profile']==p and int(r['budget'])==b and r['method']==m]
    d.sort(key=lambda r:int(r['seed']))
    assert [int(r['seed']) for r in d]==list(range(21001,21011))
    return np.array([[int(r[k]) for k in ['checks','errors','caught','missed']] for r in d])
for r in load('all_budgets.csv'):
    d=group(r['profile'],int(r['budget']),r['method'])
    assert np.array_equal(d.sum(axis=0),[int(r[k]) for k in ['checks','errors','caught','missed']])
    assert (d[:,1]==d[:,2]+d[:,3]).all()
draw=np.random.default_rng(22001).integers(0,10,(50000,10))
for r in load('paired_bootstrap.csv'):
    h=group(r['profile'],1,'hybrid')
    b=group(r['profile'],1,r['baseline'])
    assert np.array_equal(h[:,:2],b[:,:2])
    diff=h[:,2]-b[:,2]
    err=h[:,1]
    ci=np.quantile(100*diff[draw].sum(axis=1)/err[draw].sum(axis=1),[.025,.975])
    assert np.allclose([100*diff.sum()/err.sum(),*ci],[float(r[k]) for k in ('delta_pp','low_pp','high_pp')],atol=1e-6)
for r in load('metrics.csv'):
    assert int(r['errors'])==int(r['caught'])+int(r['missed'])
    assert np.isclose(float(r['recall']),int(r['caught'])/int(r['errors']))
print('Aggregate and paired checks passed')
uci=load('uci_per_seed.csv')
assert len(uci)==600 and len(set((r['profile'],r['seed'],r['budget'],r['method']) for r in uci))==600
summary=load('uci_summary.csv')
assert len(summary)==60
for r in summary:
    a=[v for v in uci if all(v[k]==r[k] for k in ('profile','method','budget'))]
    assert sorted(int(v['seed']) for v in a)==list(range(27001,27011))
    assert all(int(v['checks'])==8991*int(r['budget'])//100 for v in a)
    for k in ('checks','errors','caught'):
        assert sum(int(v[k]) for v in a)==int(r[k])
    assert np.isclose(100*int(r['caught'])/int(r['errors']),float(r['recall_pct']))
assert len(load('wsl_profile.csv'))==6
print('UCI count checks passed')
