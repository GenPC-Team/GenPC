"""Adapt official SDS-Complete input plumbing, preserving losses and schedule."""
from pathlib import Path
import argparse,json,shutil,hashlib,subprocess,difflib
import numpy as np
import open3d as o3d
ROOT=Path(__file__).resolve().parents[1];BASE=ROOT/'comparison/sds_custom2';UP=ROOT/'comparison/repos/SDS-Complete';CODE=BASE/'code'
ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,default=ROOT/'comparison/custom_2');args=ap.parse_args();comparison_root=args.root.resolve()
shutil.copytree(UP,CODE,ignore=shutil.ignore_patterns('.git','data_processing'),dirs_exist_ok=True)
u=(UP/'nerf/utils.py').read_text();orig=u
start=u.index('    try:\n        gt_mesh=',u.index('def init_model'))
end=u.index('    angle_azimuth_depth=',start)
u=u[:start]+'    gt_mesh=0\n    use_gt_mesh_for_eval=False\n\n'+u[end:]
u=u.replace('depth_im=imageio.imread(opt.depth_path)','depth_im=np.load(opt.depth_path)')
u=u.replace('K=np.array([[525,0,319.5],[0,525,239.5],[0,0,1]])','K=np.asarray(opt.sensor_intrinsic)')
u=u.replace('width=640,height=480','width=depth_im.shape[1],height=depth_im.shape[0]')
u=u.replace('np.load("data_processing/redwood_dataset/world_planes/%s.npy"%opt.object_id_number)','np.load(opt.plane_path)')
u=u.replace('measure.marching_cubes_lewiner(', 'measure.marching_cubes(')
u=u.replace('torch.load(checkpoint, map_location=self.device)','torch.load(checkpoint, map_location=self.device, weights_only=False)')
start=u.index('    if sds_W==sds_H:');end=u.index('    try:',start)
u=u[:start]+'''    K=torch.tensor(opt.sensor_intrinsic,dtype=torch.float32)
    B=1
    scale_mat=torch.diag(torch.tensor([sds_W/opt.sensor_width,sds_H/opt.sensor_height,1]))
'''+u[end:]
u=u.replace('if self.model.cuda_ray:', "if getattr(self.model, 'cuda_ray', False):")
(CODE/'nerf/utils.py').write_text(u)
main=(UP/'main.py').read_text();originalmain=main
main=main.replace("    opt = parser.parse_args()", "    parser.add_argument('--case-config', required=True)\n    opt = parser.parse_args()")
start=main.index('    opt.depth_path=');end=main.index('    opt.dir_text = True',start)
main=main[:start]+'''    import json
    for key,value in json.load(open(opt.case_config)).items():
        setattr(opt,key,value)
'''+main[end:]
main+='''
    # Export the final iterate, without GT-based checkpoint selection.
    from nerf.utils import get_surface
    from pathlib import Path
    import trimesh
    model.eval()
    _,mesh=get_surface(model.sdf_net,resolution=100)
    if not isinstance(mesh,trimesh.Trimesh):
        raise RuntimeError('Final SDF has no zero crossing')
    cam=mesh.vertices/float(trainer.scale_vertices)+trainer.mean_vertex.numpy()[None]
    E=np.asarray(opt.world_to_camera)
    mesh.vertices=(cam-E[:3,3])@E[:3,:3]
    mesh.export(str(Path(opt.workspace)/'final_world.obj'))
    np.random.seed(opt.seed)
    points=trimesh.sample.sample_surface(mesh,16384)[0]
    trimesh.PointCloud(points).export(str(Path(opt.workspace).parent/'completion.ply'))
'''
(CODE/'main.py').write_text(main)
patch=''.join(difflib.unified_diff(orig.splitlines(True),u.splitlines(True),fromfile='a/nerf/utils.py',tofile='b/nerf/utils.py'))+''.join(difflib.unified_diff(originalmain.splitlines(True),main.splitlines(True),fromfile='a/main.py',tofile='b/main.py'))
(BASE/'custom_input.patch').write_text(patch)
prompts={'ultron_figurine':'A Marvel Ultron robot figurine with a cape and a long weapon','crimson_nine_tailed_fox':'A crimson nine-tailed fox figurine','nergigante':'A Monster Hunter Nergigante dragon figurine','tank':'A tank scale model without a display base','horseman_and_horse':'A complete figurine of a rider riding a horse'}
manifest=json.loads((comparison_root/'manifest.json').read_text())
for case in manifest['cases']:
 sid=case['id'];folder=comparison_root/sid/'SDS-Complete';inp=folder/'inputs';inp.mkdir(parents=True,exist_ok=True)
 scan=ROOT/'data/custom_2'/sid/'partial_data/single_scan'
 depth=np.load(scan/'depth.npy');camera=json.loads((scan/'camera.json').read_text())
 E=np.asarray(camera['extrinsic_world_to_camera']);K=np.asarray(camera['intrinsic']).copy()
 # Open3D rays pass through (column+0.5,row+0.5); official SDS uses integer centers.
 K[:2,2]-=.5
 yy,xx=np.where(depth>0);cam=(np.linalg.inv(K)@np.stack([xx,yy,np.ones_like(xx)])*depth[yy,xx]).T
 world=(cam-E[:3,3])@E[:3,:3]
 partial=np.asarray(o3d.io.read_point_cloud(case['partial']).points)
 from scipy.spatial import cKDTree
 error=cKDTree(partial).query(world)[0].max();assert len(world)==len(partial) and error<1e-5,(sid,error)
 # Partial-only support plane at the lowest observed y, declared dataset up = +y.
 world_plane=np.array([0.,1.,0.,-partial[:,1].min()]);plane=np.linalg.inv(E).T@world_plane
 np.save(inp/'depth.npy',depth);np.save(inp/'plane.npy',plane)
 config=dict(depth_path=str(inp/'depth.npy'),plane_path=str(inp/'plane.npy'),sensor_intrinsic=K.tolist(),sensor_width=depth.shape[1],sensor_height=depth.shape[0],world_to_camera=E.tolist(),object_id_number=sid,text=prompts.get(sid,case.get('category',sid.replace('_',' '))),negative='',angle_azimuth_depth=camera['azimuth_degrees'],workspace=str(folder/'optimization'),hf_key=str(ROOT/'comparison/checkpoints/stable-diffusion-2-base'))
 (folder/'case_config.json').write_text(json.dumps(config,indent=2))
 (inp/'provenance.json').write_text(json.dumps(dict(partial=case['partial'],partial_sha256=case['partial_sha256'],depth_source=str(scan/'depth.npy'),depth_sha256=hashlib.sha256((scan/'depth.npy').read_bytes()).hexdigest(),backprojection_max_error=float(error),plane_policy='observed partial minimum y with declared +y up; no GT',world_plane=world_plane.tolist(),camera=camera,gt_used=False),indent=2))
print('Prepared',len(manifest['cases']),'calibrated SDS inputs; backprojection verified')
