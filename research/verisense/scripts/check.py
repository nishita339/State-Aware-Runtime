"""Offline checks for research, manuscript and optional local results."""
from pathlib import Path
import hashlib,sys,subprocess,os,json,argparse
import pandas as pd
base=Path(__file__).resolve().parents[1]
os.chdir(base)
def check(value,msg):
    if not value: raise ValueError(msg)
def digest(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--local',type=Path,help='Original VeriSense-Recovery directory')
    ap.add_argument('--run22',help='Step 22 directory name')
    args=ap.parse_args()
    check(sys.version_info>=(3,11) and __debug__,'Use Python 3.12 without -O')
    files=json.loads(Path('research-files.json').read_text())
    for f,d in files.items(): check(digest(Path(f))==d,'Changed reference file '+f)
    print('Verified',len(files),'research files',flush=True)
    env=dict(os.environ,PYTHONPATH=str(base/'src'),PYTHONDONTWRITEBYTECODE='1')
    for cmd in [['-m','unittest','tests.test_ticket_recovery','tests.test_temporal_research'],['manuscript/verify.py']]:
        subprocess.run([sys.executable,*cmd],check=True,env=env)
    if args.local:
        check(args.run22 and Path(args.run22).name==args.run22 and args.run22.startswith('step22-'),'Pass --run22 with the Step 22 run folder name')
        project=args.local.expanduser().resolve()
        folder=project/'runs'/args.run22
        for f in ['per_seed.csv','primary.csv','all_budgets.csv','paired_bootstrap.csv']:
            actual=pd.read_csv(folder/f)
            ref=pd.read_csv(base/'manuscript/evidence'/f)
            pd.testing.assert_frame_equal(actual,ref,check_dtype=False,atol=1e-6,rtol=1e-7)
            print('Matched local',f,len(actual),'rows')
        changed=[str(f) for top in ['ml','llm'] for f in Path(top).glob('*.py')
                 if not (project/f).is_file() or digest(project/f)!=digest(f)]
        if changed: print('Local scripts missing or different. Review before publishing:',changed)
        else: print('Local ML and LLM scripts match.')
    print('VERISENSE_STEP24_OK')
if __name__=='__main__': main()
