"""Render the manuscript table and coverage plot from the verified CSVs."""
from pathlib import Path
import sys
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE.parent/"src")]
from benchmarks.verify import read, verify
results = HERE.parent/"results"
verify(results)
names = {"logical":"Logical only", "byte_guard":"Byte equality gate",
         "full_copy":"Copy all files", "delta_copy":"Copy changed files",
         "verify_only":"Final check only", "delta_verify":"Copy changed + check",
         "select_verify":"Selective replay", "probe_1":"Selective + 1 probe",
         "probe_4":"Selective + 4 probes", "rebuild_verify":"Full prefix replay"}
with (HERE/"table.tex").open("w", encoding="utf8") as f:
    for r in read(results/"summary.csv"):
        if r["policy"] in {"verify_only", "select_verify"}:
            print(r"\addlinespace[2pt]\midrule\addlinespace[1pt]",file=f)
        items=[names[r["policy"]]]+[f"{int(r[k]):,}" for k in
              ("correct_accept","false_accept","correct_reject","false_reject","extra_evals","rewrite_bytes")]
        print(" & ".join(items)+r" \\",file=f)
plt.rcParams.update({"font.family":"DejaVu Sans", "pdf.fonttype":42, "font.size":10})
fig,ax=plt.subplots(figsize=(7.2,1.92))
series=read(results/"sweep"/"sweep_summary.csv")
for y,step in enumerate(("10", "50", "100")):
    for policy,color,delta in [("probe_1","#496382",0.16),("probe_4","#00766D",-0.16)]:
        row=next(r for r in series if r["policy"]==policy and r["steps"]==step)
        a,b=int(row["correct_accept"]),int(row["trials"])
        v=100*a/b
        ax.barh(2-y+delta,100,height=.26,color="#edf1f3")
        ax.barh(2-y+delta,v,height=.26,color=color)
        ax.text(102,2-y+delta,f"{v:.1f}%   ({a}/{b})",color=color,va="center",fontsize=9)
ax.set_yticks([2,1,0],["10 actions","50 actions","100 actions"])
ax.tick_params(axis="both", length=0, pad=6, labelcolor="#1a3148")
ax.set_xlim(0,133)
ax.set_xticks([0,25,50,75,100],["0%","25%","50%","75%","100%"],fontsize=8)
ax.spines[:].set_visible(False)
for x,lab,color in [(0,"One probe per file","#496382"),(.437,"Up to four probes per file","#00766D")]:
    ax.text(x,1.09,lab,color=color,fontweight="bold",transform=ax.transAxes)
fig.subplots_adjust(left=.156,right=.997,top=.826,bottom=.17)
fig.savefig(HERE/"coverage.pdf",metadata={"CreationDate": None})
