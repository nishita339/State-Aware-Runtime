"""Rebuild both manuscript experiments in a clean checkout. Never reuse an external model."""
import os,sys,subprocess
from pathlib import Path
import pandas as pd
ROOT=Path(__file__).resolve().parents[1]
os.chdir(ROOT)
def run(script,*args):
    print('Running',script,*args,flush=True)
    subprocess.run([sys.executable,'-u','ml/'+script+'.py',*args],check=True)
def new_run(pattern,script,*args):
    before=set(ROOT.glob(pattern))
    run(script,*args)
    after=set(ROOT.glob(pattern))-before
    if len(after)!=1: raise RuntimeError(f'Expected one new {pattern} directory')
    return after.pop().name
def compare(path,ref,keys):
    def load(f): return pd.read_csv(f).sort_values(keys).reset_index(drop=True)
    pd.testing.assert_frame_equal(load(path),load(ROOT/'manuscript/evidence'/ref),check_dtype=False,atol=1e-6,rtol=1e-7)
    print('Matched',ref,flush=True)
if __name__=='__main__':
    if (ROOT/'ml/step7_v1').exists():
        raise SystemExit('Run in a clean copy. Existing Step 7 data preserved.')
    run('build_features')
    model=new_run('ml/step9/run-*','feature_study')
    run('benchmark_step14','--run9',model)
    synthetic=ROOT/'runs'/('step14-test-'+model)/'results'
    compare(synthetic/'metrics.csv','metrics.csv',['layout','method','subset'])
    compare(synthetic/'paired.csv','paired.csv',['layout','baseline'])
    run('intel_step17')
    s18=new_run('runs/step18-*','intel_step18')
    s19=new_run('runs/step19-*','intel_step19','--run9',model,'--run18',s18)
    s20=new_run('runs/step20-*','intel_step20','--run19',s19)
    s21=new_run('runs/step21-*','intel_step21','--run20',s20)
    s22=new_run('runs/step22-*','intel_step22','--run21',s21)
    for filename,keys in [('per_seed.csv',['profile','seed','budget','method']),('paired_bootstrap.csv',['profile','baseline'])]:
        compare(ROOT/'runs'/s22/filename,filename,keys)
    print('VERISENSE_REBUILD_OK',model,s18,s19,s20,s21,s22)
