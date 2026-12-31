"""VeriSense AI 17. Intel Lab Data preparation. Run as ml/intel_step17.py in the project venv."""
from pathlib import Path
import hashlib, json, tempfile, urllib.request, shutil, subprocess, os, sys
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/"data"/"intel_lab"
URL = "https://db.csail.mit.edu/labdata/data.txt.gz"
SHA = "d99288c8f406ca6604d359ceaa0d8adfffa79e7095061a1e27dc4399f48c7225"
CREDIT = "Intel Berkeley Research Lab. Peter Bodik, Wei Hong, Carlos Guestrin, Sam Madden, Mark Paskin and Romain Thibaux."
NAMES = ["date","time","epoch","sensor","temperature","humidity","light","voltage"]
SPLITS = ["train","validation","test"]

def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()

def fetch():
    raw = BASE/"data.txt.gz"
    if not raw.exists():
        print("Downloading Intel Lab Data from MIT (34.4 MB)...")
        with tempfile.TemporaryDirectory(dir=BASE) as t:
            part=Path(t)/"download.gz"
            if shutil.which("curl"):
                subprocess.run(["curl","--disable","-fLsS","--proto","=https","--proto-redir","=https",
                                "--retry","3","--max-time","360","-o",str(part),URL],check=True)
            else:
                with urllib.request.urlopen(URL,timeout=120) as src,part.open("wb") as dst:
                    shutil.copyfileobj(src,dst)
            require(digest(part)==SHA,"Download differs from the reference file. No split created.")
            part.rename(raw)
    require(digest(raw)==SHA,"Unexpected raw file hash. Existing file preserved.")
    return raw

def load(raw):
    # Literal single spaces preserve empty fields in this specific, pinned snapshot.
    d=pd.read_csv(raw,sep=" ",header=None,names=NAMES,index_col=False,
                  dtype={"date":"str","time":"str"},on_bad_lines="error")
    require(len(d)==2313682,"Unexpected row count")
    d["timestamp"]=pd.to_datetime(d.pop("date")+" "+d.pop("time"),format="ISO8601",errors="coerce")
    counts={"raw":len(d)}
    def reject(reason,mask):
        nonlocal d
        counts[reason]=int(mask.sum())
        d=d.loc[~mask].copy()
    reject("bad_timestamp",d.timestamp.isna())
    reject("bad_sensor",~d.sensor.isin(range(1,55)))
    reject("bad_epoch",~np.isfinite(d.epoch)|(d.epoch<0)|(d.epoch%1!=0))
    reject("missing_temp_or_rh",~np.isfinite(d.temperature)|~np.isfinite(d.humidity))
    reject("humidity_outside_0_100",~d.humidity.between(0,100))
    # Explicit study choice, not an instrument limit. Raw data remain unchanged.
    reject("outside_indoor_study_0_50C",~d.temperature.between(0,50))
    d["sensor"]=d.sensor.astype("int16")
    d["epoch"]=d.epoch.astype("int64")
    reject("exact_duplicates",d.duplicated())
    reject("ambiguous_sensor_time",d.duplicated(["sensor","timestamp"],keep=False))
    d=d.sort_values(["timestamp","sensor"],ignore_index=True)
    counts["kept"]=len(d)
    require(sum(v for k,v in counts.items() if k!="raw")==counts["raw"],"Cleaning counts disagree")
    return d,counts

def segment(d):
    d=d.copy()
    delta=d.groupby("sensor",sort=False).timestamp.diff().dt.total_seconds()
    epoch_diff=d.groupby("sensor",sort=False).epoch.diff()
    reset=delta.isna()|(delta>90)|(epoch_diff<=0)|(epoch_diff>1)
    d["segment"]=reset.groupby(d.sensor,sort=False).cumsum().astype("int32")
    d["gap_s"]=delta.where(~reset).round(6)
    require((delta.dropna()>0).all(),"Non-increasing sensor timestamps")
    return d[["timestamp","sensor","epoch","temperature","humidity","light","voltage","segment","gap_s"]]

def eda(d,out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    x=d[["temperature","humidity","light","voltage","gap_s"]]
    x.describe(percentiles=[.01,.25,.5,.75,.99]).T.to_csv(out/"train_stats.csv",index_label="variable")
    high=d.temperature.gt(35)
    humid=d.humidity.ge(80)
    code=high.astype(int)+2*humid.astype(int)
    previous=code.groupby([d.sensor,d.segment]).shift()
    counts=code.value_counts().reindex(range(4),fill_value=0)
    changes=int((previous.notna() & code.ne(previous)).sum())
    sensor=d.groupby("sensor").agg(rows=("epoch","size"),segments=("segment","max"),
        median_temp=("temperature","median"),median_rh=("humidity","median"))
    sensor.to_csv(out/"train_sensors.csv")
    daily=d.groupby(d.timestamp.dt.normalize()).agg(rows=("epoch","size"),
        sensors=("sensor","nunique"),temp=("temperature","median"),rh=("humidity","median"))
    daily.to_csv(out/"train_daily.csv")
    fig,ax=plt.subplots(2,2,figsize=(11,6.5))
    fig.subplots_adjust(top=.80,hspace=.5,wspace=.24,left=.09,right=.965,bottom=.12)
    fig.text(.06,.917,"Intel Lab  /  Training data",fontsize=21,weight="bold",color="#152d46")
    fig.text(.06,.858,f"{len(d):,} records   /   {len(sensor)} sensors   /   {changes:,} changes in the original alert code within segments",fontsize=11,color="#35516a")
    for p,col,title,color in [(ax[0,0],"temperature","Temperature (°C)","#b9552e"),(ax[0,1],"humidity","Relative humidity (%)","#087969")]:
        p.hist(d[col],bins=48,color=color)
        p.set_title(title,loc="left")
        p.set_ylabel("Records")
    ax[1,0].bar(sensor.index,sensor.rows,color="#225684")
    ax[1,0].set_title("Observations by sensor ID",loc="left")
    ax[1,1].bar(range(len(daily)),daily.rows,color="#087969")
    ax[1,1].set_title("Observations by training day",loc="left")
    for p in ax.ravel():
        p.spines[["top","right"]].set_visible(False)
        p.tick_params(labelsize=9)
    fig.text(.09,.025,"Source: Intel Berkeley Research Lab  •  Date range includes partial days  •  No imputation",fontsize=9)
    fig.savefig(out/"training.png",dpi=150)
    plt.close(fig)
    return {"alert_counts":{str(k):int(v) for k,v in counts.items()},
            "code_changes":changes,"comparable_pairs":int(previous.notna().sum()),
            "training_temp_median":float(d.temperature.median()),"training_rh_median":float(d.humidity.median())}

def prepare(raw,out):
    d,counts=load(raw)
    print(f"Raw: {len(d)+counts['raw']-counts['kept']:,} | Kept: {len(d):,}")
    # Common global time cuts. Move every boundary tie into the later partition.
    edges=[0]+[int(d.timestamp.searchsorted(d.timestamp.iloc[len(d)*k//100],side="left"))
               for k in (70,85)]+[len(d)]
    require(all(0<i<len(d) and d.timestamp.iat[i-1]<d.timestamp.iat[i] for i in edges[1:-1]),
            "Overlapping time boundaries")
    spans=[]
    for j,name in enumerate(SPLITS):
        part=segment(d.iloc[edges[j]:edges[j+1]])
        spans.append(dict(split=name,rows=len(part),sensors=int(part.sensor.nunique()),
                    first=str(part.timestamp.iloc[0]),last=str(part.timestamp.iloc[-1])))
        if name=="train":
            stats=eda(part,out)
        part.to_csv(out/(name+".csv.gz"),index=False,compression={"method":"gzip","compresslevel":1,"mtime":0},
                    chunksize=50000,date_format="%Y-%m-%d %H:%M:%S.%f")
        print(f"{name:11} {len(part):9,} rows | {spans[-1]['sensors']} sensors | {spans[-1]['first']} to {spans[-1]['last']}")
        del part
    pd.DataFrame(spans).to_csv(out/"splits.csv",index=False)
    pd.DataFrame(counts.items(),columns=["stage","rows"]).to_csv(out/"cleaning.csv",index=False)
    manifest=dict(source=URL,documentation="https://db.csail.mit.edu/labdata/labdata.html",credit=CREDIT,
        raw_sha256=SHA,script_sha256=digest(Path(__file__)),cleaning=counts,splits=spans,train=stats,
        policy=["Sequential exclusions. Keep raw light and voltage as optional, unvalidated fields.",
                "0 to 50 C is an exploratory indoor filter, not calibration. Missing readings are never filled.",
                "Common chronological cuts at 70% and 85% by row count, ties in later split. Source clock as logged.",
                "Group by split, sensor and segment. Reset at gaps over 90 s or any non-unit epoch increment.",
                "Same sensors may recur across splits. No outcome labels or model evaluation generated."],
        outputs={p.name:digest(p) for p in out.iterdir() if p.is_file()})
    (out/"manifest.json").write_text(json.dumps(manifest,indent=2)+"\n",encoding="utf-8")
    return manifest

def main():
    BASE.mkdir(parents=True,exist_ok=True)
    raw=fetch()
    dest=BASE/"v1"
    if dest.exists():
        m=json.loads((dest/"manifest.json").read_text())
        require(m["script_sha256"]==digest(Path(__file__)) and all(
            digest(dest/n)==v for n,v in m["outputs"].items()),"Existing output differs. No files overwritten.")
        print("Existing split verified.",[(s["split"],s["rows"]) for s in m["splits"]])
    else:
        with tempfile.TemporaryDirectory(dir=BASE) as tmp:
            out=Path(tmp)/"split"
            out.mkdir()
            m=prepare(raw,out)
            out.rename(dest)
    print("Training only | codes 0/1/2/3:", list(m["train"]["alert_counts"].values()))
    print("Within-segment alert changes:",m["train"]["code_changes"])
    print("Saved:",dest.relative_to(ROOT),"| training.png, CSVs and manifest.json")
    print("No model fitted. Validation and test outcomes not evaluated.")
    print("VERISENSE_STEP17_OK")

if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,subprocess.SubprocessError) as e:
        sys.exit(f"STEP17_ERROR: {e}")
