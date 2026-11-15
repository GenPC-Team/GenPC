"""Official LaS-Comp text-conditioned inference; GT never enters this runner."""
import argparse,hashlib,json,os,runpy,sys,time
from pathlib import Path
import numpy as np
import open3d as o3d
from comparison_common import case_folder,assets_folder
ap=argparse.ArgumentParser()
ap.add_argument('--root',type=Path,required=True)
ap.add_argument('--sample',required=True)
ap.add_argument('--output-name',default='LaS-Comp')
ap.add_argument('--cfg-strength',type=float,default=0.0)
ap.add_argument('--rescale-t',type=float,default=4.0)
args=ap.parse_args()
root=args.root.resolve();manifest=json.loads((root/'manifest.json').read_text())
case=next(c for c in manifest['cases'] if c['id']==args.sample)
assets=assets_folder(root,manifest);repo=assets/'repos/LaS-Comp'
out=case_folder(root,manifest,args.sample)/args.output_name;out.mkdir(parents=True,exist_ok=True)
sha=lambda p:hashlib.sha256(Path(p).read_bytes()).hexdigest()
config_path=assets/'checkpoints/lascomp/text/pipeline.json'
config=json.loads(config_path.read_text())
assert 'sparse_structure_encoder' in config['args']['models'], 'LaS-Comp requires the official TRELLIS sparse encoder in pipeline.json'
partial=o3d.io.read_point_cloud(case['partial']);points=np.asarray(partial.points)
assert len(points)>0 and np.isfinite(points).all()
center=(points.min(0)+points.max(0))/2
scale=float(np.max(np.ptp(points,axis=0))/.96)
assert scale>0
normalized=(points-center)/scale
inp=out/'input_normalized.ply'
o3d.io.write_point_cloud(str(inp),o3d.geometry.PointCloud(o3d.utility.Vector3dVector(normalized)))
category=case['category']
prompt='A complete '+category+'.'
argv=[str(repo/'run_lascomp_text_condition_single.py'),'--partial-path',str(inp),'--prompt',prompt,
      '--dataset','custom','--yz-flip','--output-dir',str(out/'optimization'),
      '--ckpt-path',str(assets/'checkpoints/lascomp/text'),'--seed','1',
      '--rescale-t',str(args.rescale_t)]
meta=dict(method='LaS-Comp',conditioning='official text-conditioned TRELLIS text-xlarge',
          category_source='dataset category',prompt=prompt,negative_prompt=None,seed=1,
          partial_sha256=sha(case['partial']),gt_used=False,pipeline_config_sha256=sha(config_path),
          transform=dict(center=center.tolist(),scale=scale,yz_flip=True,
                         convention='legacy Y-up to model Z-up; no GT-derived orientation'),
          command=argv,status='running',started_at=time.time())
meta['effective_sampler_parameters'] = dict(cfg_strength=args.cfg_strength,
    cfg_interval=[1.5,1.0] if args.cfg_strength == 0 else [0.5,1.0],
    sparse_steps=100,slat_steps=25,rescale_t=args.rescale_t,
    alpha_eta=0.1,optimization_step=1,lr_sample=1e-5)
(out/'run.json').write_text(json.dumps(meta,indent=2))
os.environ['ATTN_BACKEND']='xformers'
sys.path.insert(0,str(repo));os.chdir(repo);sys.argv=argv
o3d.utility.random.seed(1)
module=runpy.run_path(argv[0],run_name='lascomp_official_single')
original_build=module['build_pipeline']
def build_benchmark_pipeline(path):
    pipeline=original_build(path)
    for params in (pipeline.sparse_structure_sampler_params['denoise'],pipeline.slat_sampler_params):
        params['cfg_strength']=args.cfg_strength
        params['cfg_interval']=meta['effective_sampler_parameters']['cfg_interval']
    return pipeline
module['main'].__globals__['build_pipeline']=build_benchmark_pipeline
module['main']()
cloud=o3d.io.read_point_cloud(str(out/'optimization/output_points.ply'))
pred=np.asarray(cloud.points)
assert len(pred)==16384 and np.isfinite(pred).all()
# Inverse of (x,y,z)->(x,-z,y), then inverse partial-only normalization.
restored=pred[:,[0,2,1]]*np.array([1,1,-1])*scale+center
cloud.points=o3d.utility.Vector3dVector(restored)
dest=out/'completion.ply';o3d.io.write_point_cloud(str(dest),cloud)
meta.update(status='complete',finished_at=time.time(),output_points=len(restored),output_sha256=sha(dest))
(out/'receipt.json').write_text(json.dumps(meta,indent=2))
(out/'run.json').write_text(json.dumps(meta,indent=2))
print('Complete',args.sample,flush=True)
