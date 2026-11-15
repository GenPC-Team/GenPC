"""Evaluate and render completed LaS-Comp paper comparisons (offline only)."""
from pathlib import Path
import json,os,subprocess,sys,hashlib
import numpy as np
import open3d as o
ROOT=Path(__file__).resolve().parents[1]
def call(args):
 subprocess.run([sys.executable,*map(str,args)],cwd=ROOT,env={**os.environ,'CUDA_VISIBLE_DEVICES':'5'},check=True)
red=ROOT/'comparison/redwood'
p=red/'manifest.json';m=json.loads(p.read_text())
if 'LaS-Comp' not in m['methods']:m['methods'].append('LaS-Comp')
p.write_text(json.dumps(m,indent=2))
call([ROOT/'scripts/evaluate_completion_comparison.py','--root',red,'--count','16384'])
scan=ROOT/'comparison/scannet_paper_easy3d'
selected=json.loads((scan/'manifest.json').read_text())
evaluation=scan/'evaluation';evaluation.mkdir(exist_ok=True)
sm=json.loads((ROOT/'comparison/manifest.json').read_text())
ids={r['sample'] for r in selected['sources']}
sm['cases']=[c for c in sm['cases'] if c['id'] in ids]
sm.update(case_subdir='../../scannet',assets_root=str(ROOT/'comparison'),scope='Five explicitly selected qualitative ScanSalon cases; not full benchmark')
if 'LaS-Comp' not in sm['methods']:sm['methods'].append('LaS-Comp')
(evaluation/'manifest.json').write_text(json.dumps(sm,indent=2))
call([ROOT/'scripts/evaluate_completion_comparison.py','--root',evaluation,'--count','2048'])
for base,case_root,stem in [(red/'paper_easy3d',red,'redwood6_lascomp_sphere4'),(scan,ROOT/'comparison/scannet','scannet5_lascomp_sphere4')]:
 grid=json.loads((base/'manifest.json').read_text())
 index=grid['columns'].index('Ours');grid['columns'].insert(index,'LaS-Comp')
 for rec in grid['sources']:
  path=case_root/rec['sample']/'LaS-Comp/completion.ply';assert path.exists()
  rec['paths'].insert(index,str(path))
  xyz=[np.asarray(o.io.read_point_cloud(s).points) for s in rec['paths']]
  basis=np.array(rec['basis']);center=(xyz[0].min(0)+xyz[0].max(0))/2
  xy=np.concatenate([(p-center)@basis[:,:2] for p in xyz])
  lo,hi=xy.min(0),xy.max(0);mid=(lo+hi)/2;half=max(hi-lo)*1.035/2
  rec['bounds']=[(mid-half).tolist(),(mid+half).tolist()]
  rec['sha256']=[hashlib.sha256(Path(s).read_bytes()).hexdigest() for s in rec['paths']]
 folder=base/'with_lascomp_cfg0';folder.mkdir(exist_ok=True)
 (folder/'input_manifest.json').write_text(json.dumps(grid,indent=2))
 call([ROOT/'scripts/render_custom_easy3d.py','--manifest',folder/'input_manifest.json','--output-dir',folder,'--stem',stem])
