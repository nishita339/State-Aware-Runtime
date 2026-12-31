"""VeriSense AI Step 22. Descriptive, paired schedule analysis of locked Step 21 outputs."""
from pathlib import Path
import argparse,hashlib,json,tempfile,re,shutil
import numpy as np
import pandas as pd
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.lines import Line2D
plt.rcParams.update({'pdf.fonttype':42,'font.size':10,'axes.spines.top':False,'axes.spines.right':False,'text.color':'#19334b','axes.labelcolor':'#19334b','axes.titlecolor':'#19334b','axes.edgecolor':'#bcc8d3','xtick.color':'#42576a','ytick.color':'#42576a'})
root=Path(__file__).resolve().parents[1]
def check(ok):
    if not ok: raise ValueError('Step 21 integrity or count check failed. Preserve the original run.')
def sha(f):
    with f.open('rb') as fp: return hashlib.file_digest(fp,'sha256').hexdigest()
ap=argparse.ArgumentParser()
ap.add_argument('--run21',required=True)
name=ap.parse_args().run21
check(re.fullmatch(r'step21-[\w-]+',name))
src=root/'runs'/name
hashes=json.loads((src/'complete.json').read_text())
for f in ['lock.json','per_seed.csv','summary.csv','paired.csv','report.txt']:
    check(sha(src/f)==hashes[f])
lock=json.loads((src/'lock.json').read_text())
check(lock['split']=='test' and lock['protocol']['primary_budget']==1)
df=pd.read_csv(src/'per_seed.csv')
methods=['threshold','hybrid','ml','oldest','stale_random','random']
labels=['Threshold','Hybrid','ML','Oldest first','Random stale','Random']
colors=['#006e65','#c24b12','#3158ac','#78529d','#997116','#586574']
profiles=['brief','bursty']
budgets=[1,2,5,10,20]
keys=['profile','seed','budget','method']
grid=pd.MultiIndex.from_product([profiles,range(21001,21011),budgets,methods],names=keys)
check(df.set_index(keys).index.sort_values().equals(grid.sort_values()))
check(((df.checks==282866*df.budget//100)&(df.errors==df.caught+df.missed)&(df.caught>=0)&(df.missed>=0)&(df.caught<=df.checks)).all())
check(df.groupby(['profile','seed']).errors.nunique().eq(1).all())
g=df.groupby(['profile','budget','method'])[['checks','errors','caught','missed']].sum()
old=pd.read_csv(src/'summary.csv').set_index(['profile','budget','method'])
check(g.equals(old[g.columns].sort_index()))
g['recall_pct']=100*g.caught/g.errors.replace(0,np.nan)
g['precision_pct']=100*g.caught/g.checks
g['checks_per_schedule']=g.checks//10
print('Verified 600 results and 60 pooled counts.')
pairs=[]
draws=np.random.default_rng(22001).integers(0,10,(50000,10))
orig=pd.read_csv(src/'paired.csv').set_index(['profile','budget','baseline'])
for p in profiles:
    part=df[(df.profile==p)&(df.budget==1)]
    hits=part.pivot(index='seed',columns='method',values='caught').sort_index()
    errors=part.groupby('seed').errors.first().to_numpy()
    check((errors>0).all())
    for base in ['threshold','ml']:
        gap=(hits.hybrid-hits[base]).to_numpy()
        delta=100*gap.sum()/errors.sum()
        check(np.isclose(delta,orig.loc[(p,1,base),'delta_pp']))
        boot=100*gap[draws].sum(axis=1)/errors[draws].sum(axis=1)
        lo,hi=np.quantile(boot,[.025,.975])
        pairs.append(dict(profile=p,baseline=base,net_hits=gap.sum(),delta_pp=delta,low_pp=lo,high_pp=hi,
            wins=(gap>0).sum(),ties=(gap==0).sum(),losses=(gap<0).sum()))
        print(f'{p:7} Hybrid vs {base:9} {delta:+.2f} pp [{lo:+.2f}, {hi:+.2f}]')
tab=pd.DataFrame(pairs)
out=Path(tempfile.mkdtemp(prefix='step22-',dir=root/'runs'))
g.to_csv(out/'all_budgets.csv',float_format='%.6f')
g.xs(1,level='budget').to_csv(out/'primary.csv',float_format='%.6f')
tab.to_csv(out/'paired_bootstrap.csv',index=False,float_format='%.6f')
shutil.copyfile(src/'per_seed.csv',out/'per_seed.csv')
def header(fig,num,title,sub):
    fig.text(.06,.932,'VeriSense AI     /     TEMPORAL TEST                                        '+num+'     /     INTEL LAB',fontsize=10,color='#006e65',weight='bold')
    fig.text(.06,.847,title,fontsize=19,weight='bold')
    fig.text(.06,.792,sub,fontsize=10.4)
def export(fig,file):
    fig.savefig(out/(file+'.pdf'))
    fig.savefig(out/(file+'.png'),dpi=320)
    pdf.savefig(fig)
    plt.close(fig)
with PdfPages(out/'VeriSense-Step22-Figures.pdf') as pdf:
    fig,axs=plt.subplots(1,2,figsize=(10,6.3),sharey=True)
    fig.subplots_adjust(left=.105,right=.95,bottom=.266,top=.675,wspace=.13)
    header(fig,'01','Recall at five verification budgets','Each method checks the same number of outputs. The primary budget is 1% (2,828 checks per schedule).')
    for j,(ax,p) in enumerate(zip(axs,profiles)):
        e=g.loc[(p,1,'ml'),'errors']
        ax.set_title(f'{p.capitalize()} failures   /   {e} pooled errors',loc='left',fontsize=11,weight='bold',pad=10)
        for k,m in reversed(list(enumerate(methods))):
            y=[g.loc[(p,b,m),'recall_pct'] for b in budgets]
            ax.plot(budgets,y,color=colors[k],marker='os^DvX'[k],markersize=5,lw=1.8,ls='-' if k<3 else '--',label=labels[k])
        ax.set_xscale('log')
        ax.set_xticks(budgets,[str(b)+'%' for b in budgets])
        ax.minorticks_off()
        ax.set_ylim(-3,104)
        ax.set_xlabel('Verification budget')
        ax.grid(axis='y',alpha=.23)
    axs[0].set_ylabel('Error recall (%)')
    handles,names=axs[0].get_legend_handles_labels()
    fig.legend(handles[::-1],names[::-1],loc='lower center',bbox_to_anchor=(.5,.107),ncol=6,frameon=False,columnspacing=1.2,fontsize=9)
    fig.text(.06,.049,'One 282,866-reading trace, replayed with 10 simulated refresh schedules per profile. Budget axis uses a log scale.',fontsize=9)
    export(fig,'recall_by_budget')
    fig,ax=plt.subplots(figsize=(10,6.3))
    fig.subplots_adjust(left=.29,right=.70,top=.71,bottom=.255)
    header(fig,'02','Hybrid beats ML but trails the threshold rule at 1%','Differences in pooled recall, in percentage points. Positive values favour the hybrid method.')
    ax.axvline(0,color='#52667a',ls='--',lw=1)
    ys=[3.5,2.5,1,0]
    ax.set_ylim(-.55,4.1)
    ax.axhline(1.75,color='#dee6ed')
    for y,row in zip(ys,pairs):
        color=colors[0 if row['baseline']=='threshold' else 2]
        ax.plot([row['low_pp'],row['high_pp']],[y,y],lw=2.3,color=color)
        ax.scatter(row['delta_pp'],y,s=65,color=color,zorder=3)
        ax.text(1.04,y,"{delta_pp:+.2f}   [{low_pp:+.2f}, {high_pp:+.2f}]".format(**row),transform=ax.get_yaxis_transform(),va='center',fontsize=10)
    ax.set_yticks(ys,['Brief     vs threshold','Brief     vs ML','Bursty     vs threshold','Bursty     vs ML'])
    ax.set_xlim(-max(8,abs(tab.low_pp.min())+1),max(8,tab.high_pp.max()+1))
    ax.set_xlabel('Hybrid minus comparator (pp)')
    ax.spines['left'].set_visible(False)
    ax.tick_params(axis='y',length=0,pad=13)
    ax.text(1.04,1.02,'Estimate   [95% interval]',transform=ax.transAxes,fontsize=10,weight='bold')
    fig.text(.06,.113,'Paired percentile bootstrap, 50,000 draws of 10 schedules with replacement. Each draw preserves method pairing.',fontsize=9)
    fig.text(.06,.069,'Intervals describe simulated schedule variation on a single trace. They exclude uncertainty across sites or time periods.',fontsize=9)
    export(fig,'primary_differences')
(out/'README.txt').write_text(f'''VeriSense AI Step 22 | Source run {name}
Real Intel Berkeley Research Lab readings. Refresh failures are simulated. No repairs or new model fitting.
The test period uses 282,866 rows. All 10 schedules per profile reuse those rows. Error counts are pooled occurrences.
Recall = total errors selected / total errors. Precision = total errors selected / total checks.
The primary budget of 1% allows one check per full batch of 100, zero in the final 66. Other budgets are descriptive.
For each profile and comparator, resample 10 whole paired schedules with replacement 50,000 times (NumPy seed 22001).
Each draw recomputes 100 times the sum of hybrid minus comparator hits divided by the sum of errors.
Report empirical 2.5 and 97.5 percentiles. These exploratory intervals are conditional on a single trace and fixed model.
They do not establish generalisation or significance across deployments. No adjustment for multiple comparisons.
The choice of bootstrap procedure was made after the test. The primary comparisons were specified in Step 20.
Source data https://db.csail.mit.edu/labdata/labdata.html
Credit Peter Bodik, Wei Hong, Carlos Guestrin, Sam Madden, Mark Paskin and Romain Thibaux.
Step 21 results SHA256 {hashes['per_seed.csv']}
''')
print('Saved:',out.relative_to(root))
print('Schedule variation only. One trace, simulated failures.')
print('VERISENSE_STEP22_OK')
