"""Run calibrated official SDS-Complete; GT excluded from inference."""
from pathlib import Path
import argparse,json,os,subprocess,sys,time,hashlib
import numpy as np
import open3d as o3d
ROOT=Path(__file__).resolve().parents[1]
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def main():
 ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,default=ROOT/'comparison/custom_2');ap.add_argument('--sample',required=True);ap.add_argument('--smoke',action='store_true');args=ap.parse_args()
 root=args.root.resolve();sid=args.sample;d=root/sid/'SDS-Complete';code=ROOT/'comparison/sds_custom2/code'
 manifest=json.loads((root/'manifest.json').read_text());case=next(c for c in manifest['cases'] if c['id']==sid)
 cfg=json.loads((d/'case_config.json').read_text());steps=100 if args.smoke else 200200
 if args.smoke:
  d=d/'smoke';d.mkdir(exist_ok=True);cfg['workspace']=str(d/'optimization');(d/'case_config.json').write_text(json.dumps(cfg,indent=2))
 if (d/'receipt.json').exists():
  old=json.loads((d/'receipt.json').read_text());assert old['output_sha256']==sha(d/'completion.ply') and old['partial_sha256']==sha(case['partial']);print('RESUME',sid);return
 state=dict(method='SDS-Complete',sample=sid,status='running',started_at=time.time(),iterations=steps,seed=0,gt_used=False,partial_sha256=sha(case['partial']),config=cfg,adaptation_patch_sha256=sha(ROOT/'comparison/sds_custom2/custom_input.patch'),checkpoint=str(ROOT/'comparison/checkpoints/stable-diffusion-2-base'),source_commit=subprocess.check_output(['git','-C',str(ROOT/'comparison/repos/SDS-Complete'),'rev-parse','HEAD'],text=True).strip(),coordinate_transform='sensor coordinates and official partial normalization; exact inverse to original world at export',smoke_only=args.smoke)
 (d/'run.json').write_text(json.dumps(state,indent=2))
 cmd=[sys.executable,'-u',str(code/'main.py'),'--case-config',str(d/'case_config.json'),'--iters',str(steps),'--seed','0']
 env={**os.environ,'OMP_NUM_THREADS':'4','OPENBLAS_NUM_THREADS':'4','HF_HUB_OFFLINE':'1'}
 try:
  with (d/'training.log').open('a') as f:subprocess.run(cmd,cwd=code,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
  p=d/'completion.ply';cloud=o3d.io.read_point_cloud(str(p));xyz=np.asarray(cloud.points)
  assert xyz.shape==(16384,3) and np.isfinite(xyz).all()
  state.update(status='complete',output_points=len(xyz),output_sha256=sha(p),inference_seconds=time.time()-state['started_at'])
  (d/'receipt.json').write_text(json.dumps(state,indent=2))
 except Exception as exc:
  state.update(status='failed',error=repr(exc));raise
 finally:(d/'run.json').write_text(json.dumps(state,indent=2))
if __name__=='__main__':main()
