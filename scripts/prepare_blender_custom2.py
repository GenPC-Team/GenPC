"""Prepare Custom2 comparison with existing Cycles renderer and saved scan cameras."""
from pathlib import Path
import json, hashlib, shutil, argparse
import numpy as np
import open3d as o3d
from fpsample import fps_sampling
ROOT=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--output-name',default='custom_2');parser.add_argument('--root',type=Path,default=ROOT/'comparison/custom_2');args=parser.parse_args();comparison_root=args.root.resolve()
OUT=ROOT/'comparison/blender_rendering'/args.output_name
OUT.mkdir(parents=True,exist_ok=True)
shutil.copy2(ROOT/'comparison/blender_rendering/sketchfab/render.py',OUT/'render.py')
manifest=json.loads((comparison_root/'manifest.json').read_text())
methods=['input',*manifest['methods'],'CompAgent_texture','GT']
configs={};audit={}
for case in manifest['cases']:
 sid=case['id'];d=OUT/'data'/sid;d.mkdir(parents=True,exist_ok=True)
 camera=json.loads((ROOT/'data/custom_2'/sid/'sample.json').read_text())['camera']
 eye=np.asarray(camera['eye'])-np.asarray(camera['target']);eye/=np.linalg.norm(eye)
 right=np.cross([0,1,0],eye);right/=np.linalg.norm(right);up=np.cross(eye,right)
 audit[sid]={};allp=[]
 paths={'input':case['partial'],'GT':case['gt_offline_only'],'CompAgent_texture':case['ours_visualization_texture']}
 paths.update({m:str(comparison_root/sid/m/'completion.ply') for m in manifest['methods']})
 for method in methods:
  src=Path(paths[method]);cloud=o3d.io.read_point_cloud(str(src));p=np.asarray(cloud.points).astype(np.float32)
  colors=(np.asarray(cloud.colors)*255).round().astype(np.uint8) if cloud.has_colors() else np.full((len(p),3),255,np.uint8)
  n=len(p)
  if n>16384:
   ids=fps_sampling(p,16384,start_idx=0);np.save(d/(method+'_indices.npy'),ids);p=p[ids];colors=colors[ids]
  np.savez(d/(method+'.npz'),points=p,colors=colors);allp.append(p)
  audit[sid][method]={'source':str(src),'sha256':hashlib.sha256(src.read_bytes()).hexdigest(),'source_count':n,'display_count':len(p)}
 span=np.ptp(np.concatenate(allp)@np.stack([right,up],axis=1),axis=0).max()
 configs[sid]={'eye_raw':eye.tolist(),'up_raw':[0,1,0],'radius':float(span*.003),'methods':methods,'azimuth':camera['azimuth_degrees'],'elevation':camera['elevation_degrees'],'camera_source':'saved acquisition camera'}
(OUT/'camera_settings.json').write_text(json.dumps(configs,indent=2))
(OUT/'data_manifest.json').write_text(json.dumps(audit,indent=2))
print(OUT)
