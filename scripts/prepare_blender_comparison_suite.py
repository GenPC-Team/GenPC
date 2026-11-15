from pathlib import Path
import json,ctypes,subprocess,shutil,math
import numpy as np
import open3d as o
from scipy.spatial import cKDTree
R=Path('/data/project/cr/CompAgent/comparison/blender_rendering')
T=R/'CompAgent_PointCloud_Rendering'
subprocess.run(['gcc','-O3','-shared','-fPIC',str(T/'fps.c'),'-o',str(R/'fps.so')],check=True)
lib=ctypes.CDLL(str(R/'fps.so'));lib.fps.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.c_int,ctypes.c_void_p]
script=(T/'render_figure6.py').read_text().replace("pref.compute_device_type='METAL'","pref.compute_device_type='CUDA'").replace("dev.type=='METAL'","dev.type=='CUDA'")
script=script.replace("for method in ['input','PoinTr','SnowflakeNet','AdaPoinTr','ComPC','CompAgent_texture']:","for method in cfg.get('methods', a.methods):")
script=script.replace("obj=point_object(method,pts-center,cols,rgb if method=='CompAgent_texture' else blue,scene,radius,normals);obj.hide_render=True;objects.append(obj)","""if method=='GT' and cfg.get('gt_mesh'):
   src=np.load(R/cfg['gt_mesh']);mesh=bpy.data.meshes.new('GT');mesh.from_pydata((src['vertices']@rotation.T-center).tolist(),[],src['faces'].tolist());mesh.update()
   obj=bpy.data.objects.new('GT',mesh);scene.collection.objects.link(obj);mesh.materials.append(blue)
   for polygon in mesh.polygons:polygon.use_smooth=True
  else:obj=point_object(method,pts-center,cols,rgb if method=='CompAgent_texture' else blue,scene,radius,normals)
  obj.hide_render=True;objects.append(obj)""")
script=script.replace("'point_count':16384","'point_counts':{k:len(v[0]) for k,v in data.items()}")
for dataset in ['sketchfab','redwood','scannet']:
 D=R/dataset;D.mkdir(exist_ok=True)
 (D/'render.py').write_text(script)
 if dataset=='sketchfab':
  for name in ['data','shading_normals']:shutil.copytree(T/name,D/name,dirs_exist_ok=True)
  shutil.copy2(T/'camera_settings.json',D/'camera_settings.json')
  # The supplied rendering package omits GT. The existing paper comparison
  # contains aligned GT for these same seven cases; keep its source explicit.
  paper=json.loads((R.parents[1]/'comparison/custom/paper_figure/manifest.json').read_text())
  configs=json.loads((D/'camera_settings.json').read_text())
  audit=json.loads((T/'data_manifest.json').read_text())
  for rec in paper['sources']:
   sid=rec['sample'];src=Path(rec['paths'][paper['columns'].index('GT')]);cloud=o.io.read_point_cloud(str(src))
   p=np.asarray(cloud.points).astype(np.float32);n=len(p)
   if n>16384:
    idx=np.empty(16384,np.int32);lib.fps(p.ctypes.data,n,len(idx),idx.ctypes.data);p=p[idx]
    np.save(D/'data'/sid/'GT_indices.npy',idx)
   np.savez(D/'data'/sid/'GT.npz',points=p,colors=np.full((len(p),3),255,np.uint8))
   if configs[sid].get('normal_blend',0):
    neighbors=cKDTree(p).query(p,k=24)[1]
    centered=p[neighbors];centered-=centered.mean(axis=1,keepdims=True)
    covariance=np.einsum('nki,nkj->nij',centered,centered)
    _,eigenvectors=np.linalg.eigh(covariance)
    normals=D/'shading_normals'/sid;normals.mkdir(parents=True,exist_ok=True)
    np.save(normals/'GT.npy',eigenvectors[:,:,0].astype('float32'))
   configs[sid]['methods']=['input','PoinTr','SnowflakeNet','AdaPoinTr','ComPC','CompAgent_texture','GT']
   audit[sid]['GT']={'source':str(src),'source_count':n,'rendered_count':len(p),'original_rgb':False}
  # Paper view selection: one camera per case, shared by all seven methods.
  for sid,azimuth in {'hydra_creature':60,'light_helicopter':120,
                      'single_engine_airplane':0,'tyrannosaurus_rex_skeleton':30}.items():
   elevation=18
   az=math.radians(azimuth);el=math.radians(elevation)
   configs[sid]['eye_raw']=[math.cos(az)*math.cos(el),math.sin(el),math.sin(az)*math.cos(el)]
   configs[sid]['azimuth']=azimuth;configs[sid]['elevation']=elevation
  (D/'camera_settings.json').write_text(json.dumps(configs,indent=2))
  (D/'figure_cases.json').write_text(json.dumps([sid for sid in configs if sid!='wolf'],indent=2)+'\n')
  (D/'data_manifest.json').write_text(json.dumps(audit,indent=2))
  continue
 base=Path('/data/project/cr/CompAgent/comparison')
 grid=json.loads((base/('redwood/paper_easy3d' if dataset=='redwood' else 'scannet_paper_easy3d')/'with_lascomp_cfg0/input_manifest.json').read_text())
 configs={};audit={}
 for rec in grid['sources']:
  sid=rec['sample'];folder=D/'data'/sid;folder.mkdir(parents=True,exist_ok=True)
  methods=[{'Input':'input','Ours':'CompAgent_texture'}.get(x,x) for x in grid['columns']]
  basis=np.array(rec['basis']);allp=[];audit[sid]={}
  for method,path in zip(methods,rec['paths']):
   cloud=o.io.read_point_cloud(path);p=np.asarray(cloud.points).astype(np.float32);col=(np.asarray(cloud.colors)*255).round().astype(np.uint8) if cloud.has_colors() else np.full((len(p),3),255,np.uint8)
   n=len(p)
   if len(p)>16384:
    idx=np.empty(16384,np.int32);lib.fps(p.ctypes.data,len(p),len(idx),idx.ctypes.data);p=p[idx];col=col[idx];np.save(folder/(method+'_indices.npy'),idx)
   np.savez(folder/(method+'.npz'),points=p,colors=col);allp.append(p)
   audit[sid][method]={'source':path,'source_count':n,'display_count':len(p)}
  span=np.ptp(np.concatenate(allp)@basis[:,:2],axis=0).max()
  cfg={'eye_raw':basis[:,2].tolist(),'up_raw':basis[:,1].tolist(),'radius':float(span*.003),'methods':methods}
  if rec.get('gt_mesh'):
   mesh=o.io.read_triangle_mesh(rec['gt_mesh']);np.savez(folder/'gt_mesh.npz',vertices=np.asarray(mesh.vertices),faces=np.asarray(mesh.triangles));cfg['gt_mesh']=str((folder/'gt_mesh.npz').relative_to(D))
  configs[sid]=cfg
 (D/'camera_settings.json').write_text(json.dumps(configs,indent=2));(D/'data_manifest.json').write_text(json.dumps(audit,indent=2))
print('PREPARED')
