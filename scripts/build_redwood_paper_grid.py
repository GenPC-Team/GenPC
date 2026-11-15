"""Build original six Redwood paper rows from verified comparison artifacts."""
from pathlib import Path
import hashlib,json,subprocess,sys
import numpy as np
import open3d as o
import torch
root=Path(__file__).resolve().parents[1]
r=root/'comparison/redwood'
m=json.loads((r/'manifest.json').read_text())
out=r/'paper_easy3d';out.mkdir(exist_ok=True)
names=['Input','PoinTr','SnowflakeNet','AdaPoinTr','ComPC','Ours','GT']
records=[]
for c in m['cases']:
 sid=c['id'];d=r/sid
 paths=[Path(c['partial'])]+[d/n/'completion.ply' for n in names[1:5]]+[Path(c['ours_visualization_texture']),Path(c['gt_offline_only'])]
 xyz=[np.asarray(o.io.read_point_cloud(str(p)).points) for p in paths]
 plain=np.asarray(o.io.read_point_cloud(str(d/'ours/completion.ply')).points)
 assert np.array_equal(xyz[-2],plain)
 camfile=root/'workspace/astra_final/redwood'/sid/'inputs/camera'/sid/'camera.pth'
 cam=torch.load(camfile,map_location='cpu',weights_only=False)
 basis=cam.extrinsics.view_matrix()[0,:3,:3].cpu().numpy().T
 center=(xyz[0].min(0)+xyz[0].max(0))/2
 xy=np.concatenate([(a-center)@basis[:,:2] for a in xyz]);lo,hi=xy.min(0),xy.max(0);mid=(lo+hi)/2;half=max(hi-lo)*1.035/2
 records.append(dict(sample=sid,view=[0,0],basis=basis.tolist(),bounds=[(mid-half).tolist(),(mid+half).tolist()],paths=list(map(str,paths)),camera_source=str(camfile),sha256=[hashlib.sha256(p.read_bytes()).hexdigest() for p in paths]))
(out/'manifest.json').write_text(json.dumps(dict(columns=names,sources=records,selection='Same six identities as existing paper Redwood figure',texture_geometry_verified=True),indent=2))
subprocess.run([sys.executable,str(root/'scripts/render_custom_easy3d.py'),'--manifest',str(out/'manifest.json'),'--output-dir',str(out/'current_baselines'),'--stem','redwood6_sphere4'],check=True)
