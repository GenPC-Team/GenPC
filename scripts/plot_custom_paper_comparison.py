"""Paper grid with selected views and shared, tightly fitted row bounds."""
from pathlib import Path
import json
import hashlib
import numpy as np
import open3d as o3d
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt

ROOT=Path(__file__).resolve().parents[1]/'comparison/custom'
IDS=['cartoon_fox','handheld_power_drill','hydra_creature','light_helicopter',
     'single_engine_airplane','wolf','tyrannosaurus_rex_skeleton']
METHODS=['Input','PoinTr','SnowflakeNet','AdaPoinTr','ComPC','Ours','GT']
out=ROOT/'paper_figure';out.mkdir(exist_ok=True)
manifest=json.loads((ROOT/'manifest.json').read_text())
cases={c['id']:c for c in manifest['cases']}
plt.rcParams.update({'font.family':'DejaVu Serif','pdf.fonttype':42})
prepared=[]
for sid in IDS:
    c=cases[sid];d=ROOT/sid
    paths=[Path(c['partial'])]+[d/m/'completion.ply' for m in METHODS[1:5]]+[Path(c['ours_visualization_texture']),Path(c['gt_offline_only'])]
    clouds=[o3d.io.read_point_cloud(str(p)) for p in paths]
    xyz=[np.asarray(cl.points) for cl in clouds]
    view=[30.,20.] if sid=='light_helicopter' else [120.,20.]
    az,el=np.deg2rad(view)
    right=np.array([np.cos(az),0,-np.sin(az)])
    up=np.array([-np.sin(el)*np.sin(az),np.cos(el),-np.sin(el)*np.cos(az)])
    basis=np.stack([right,up],1);direction=np.cross(right,up)
    center=(xyz[0].min(0)+xyz[0].max(0))/2
    xy=[(a-center)@basis for a in xyz]
    all_xy=np.concatenate(xy)
    low,high=all_xy.min(0),all_xy.max(0)
    mid=(low+high)/2;span=np.full(2,np.max(high-low)*1.035)
    bounds=[mid-span/2,mid+span/2]
    prepared.append((paths,clouds,xyz,center,xy,direction,view,bounds,span[1]/span[0]))
heights=[v[-1] for v in prepared]
width=18.
fig,axes=plt.subplots(7,7,figsize=(width,width+.4))
records=[]
for row,sid in enumerate(IDS):
    paths,clouds,xyz,center,xy,direction,view,bounds,ratio=prepared[row]
    for col,(name,a,points,cloud) in enumerate(zip(METHODS,xy,xyz,clouds)):
        ax=axes[row,col];ax.set_aspect('equal');ax.axis('off')
        ax.set_xlim(bounds[0][0],bounds[1][0]);ax.set_ylim(bounds[0][1],bounds[1][1])
        if row==0:ax.set_title(name,fontsize=17,fontweight='bold',pad=7)
        ids=np.random.default_rng(6145).choice(len(a),min(12000,len(a)),replace=False)
        color='#303030' if name=='Input' else '#74add1'
        if name=='Ours':
            ids=ids[np.argsort((points[ids]-center)@direction)]
            color=np.asarray(cloud.colors)[ids]
        ax.scatter(a[ids,0],a[ids,1],s=.48,c=color,linewidths=0,rasterized=True)
    records.append(dict(sample=sid,view= view,bounds=np.asarray(bounds).tolist(),paths=[str(p) for p in paths],
                        sha256=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]))
fig.subplots_adjust(left=.005,right=.995,bottom=.005,top=.975,wspace=.015,hspace=.025)
for ext in ['png','pdf']:
    fig.savefig(out/f'custom7_comparison.{ext}',dpi=300,facecolor='white',bbox_inches='tight',pad_inches=.03)
plt.close(fig)
(out/'manifest.json').write_text(json.dumps(dict(rows=IDS,columns=METHODS,view_policy='helicopter first view (30,20); others second (120,20)',seed=6145,display_points=12000,scale='equal square cells; common maximum extent across rows; shared scale within each row; no clipping',reference='exp_redwood_subset_rows_1_4_5_6_7_8_bold_titles.pdf',sources=records),indent=2))
print(out)
