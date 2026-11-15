"""Conservative, scale-adaptive postprocessing of indexed final point clouds.

No GT, category-specific settings or topology reconstruction. Preserve raw archive.
"""
from pathlib import Path
import argparse,csv,hashlib,json,os
from concurrent.futures import ThreadPoolExecutor
import numpy as np
import open3d as o3d
from scipy.spatial import cKDTree

PARAMS=dict(neighbors=24,outlier_local_ratio=3.,outlier_mad=6.,iterations=2,
            relaxation=.35,step_spacing_cap=.35,planarity_ratio=.15,line_ratio=.2)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def process_points(points):
    p=np.asarray(points,dtype=np.float64);n=len(p)
    if n<26 or not np.isfinite(p).all():raise ValueError('Need at least26 finite points')
    tree=cKDTree(p);dist,ids=tree.query(p,k=25,workers=1)
    spacing=dist[:,1:].mean(axis=1);local=np.median(spacing[ids[:,1:]],axis=1)
    med=np.median(spacing);mad=1.4826*np.median(np.abs(spacing-med))
    keep=~((spacing>3*np.maximum(local,1e-12)) & (spacing>med+6*max(mad,1e-12)))
    source_ids=np.flatnonzero(keep);p=p[keep].copy();original=p.copy()
    for _ in range(2):
        tree=cKDTree(p);new=p.copy()
        for start in range(0,len(p),2048):
            block=p[start:start+2048];d,j=tree.query(block,k=25,workers=1)
            neighbors=p[j[:,1:]];delta=neighbors-block[:,None,:]
            radius=np.maximum(d[:,-1],1e-12)
            w=np.exp(-2*(d[:,1:]/radius[:,None])**2);w/=w.sum(axis=1)[:,None]
            center=np.einsum('bi,bij->bj',w,neighbors)
            v=neighbors-center[:,None,:]
            cov=np.einsum('bi,bij,bik->bjk',w,v,v)
            eigen,axes=np.linalg.eigh(cov);normal=axes[:,:,0]
            # Only confidently planar neighborhoods: avoid moving tips/thin curves.
            plane=np.clip(1-eigen[:,0]/np.maximum(.15*eigen[:,1],1e-20),0,1)
            line=np.clip((eigen[:,1]/np.maximum(eigen[:,2],1e-20)-.2)/.3,0,1)
            step=.35*plane*line*np.einsum('bi,bi->b',center-block,normal)
            cap=.35*np.median(d[:,1:5],axis=1)
            step=np.clip(step,-cap,cap)
            new[start:start+len(block)]=block+step[:,None]*normal
        p=new
    displacement=np.linalg.norm(p-original,axis=1)
    return p,source_ids,dict(input_points=n,output_points=len(p),removed_points=n-len(p),
        removed_fraction=float(1-len(p)/n),median_input_spacing=float(med),
        displacement_mean=float(displacement.mean()),displacement_p99=float(np.quantile(displacement,.99)),
        displacement_max=float(displacement.max()))

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,default=Path('workspace/astra_final'))
    ap.add_argument('--workers',type=int,default=2);ap.add_argument('--samples',nargs='*');a=ap.parse_args();root=a.root.resolve()
    rows=list(csv.DictReader((root/'sample_index.csv').open()));rows=[r for r in rows if not a.samples or r['sample'] in a.samples]
    out=root/'postprocessed';out.mkdir(exist_ok=True)
    def run(row):
        source=root/row['final'];partial=root/row['partial'];dest=out/row['dataset']/row['sample'];dest.mkdir(parents=True,exist_ok=True)
        receipt=dest/'postprocess.json';before=sha(source)
        if receipt.exists():
            old=json.loads(receipt.read_text())
            if old['source_sha256']==before and old['parameters']==PARAMS and all(sha(Path(k))==v for k,v in old['outputs'].items()):return old
        cloud=o3d.io.read_point_cloud(str(source));points=np.asarray(cloud.points);p,ids,stats=process_points(points)
        np.save(dest/'retained_source_indices.npy',ids)
        outputs={}
        def write(name,c):
            path=dest/name;assert o3d.io.write_point_cloud(str(path),c,write_ascii=False);outputs[str(path)]=sha(path)
        clean=o3d.geometry.PointCloud(o3d.utility.Vector3dVector(p))
        if cloud.has_colors():clean.colors=o3d.utility.Vector3dVector(np.asarray(cloud.colors)[ids])
        write('final_denoised_smoothed.ply',clean)
        texture=source.with_name(source.stem+'_pixal_texture.ply')
        texture_hash=None
        if texture.exists():
            tex=o3d.io.read_point_cloud(str(texture));assert np.array_equal(points,np.asarray(tex.points)),texture
            texture_hash=sha(texture);clean.colors=o3d.utility.Vector3dVector(np.asarray(tex.colors)[ids]);write('final_denoised_smoothed_pixal_texture.ply',clean)
        obs=o3d.io.read_point_cloud(str(partial));obs.paint_uniform_color([.1,.3,1]);clean.paint_uniform_color([1,.15,.1]);write('final_red_partial_blue.ply',clean+obs)
        check=o3d.io.read_point_cloud(str(dest/'final_denoised_smoothed.ply'));assert len(check.points)==len(ids) and np.isfinite(np.asarray(check.points)).all()
        assert sha(source)==before
        info=dict(dataset=row['dataset'],sample=row['sample'],source=str(source),source_sha256=before,texture_sha256=texture_hash,partial=str(partial),partial_sha256=sha(partial),parameters=PARAMS,statistics=stats,outputs=outputs,gt_used=False,metrics='NOT_REEVALUATED',method='local-density outlier rejection followed by confidence-gated local-plane projection',code_sha256=sha(Path(__file__)))
        receipt.write_text(json.dumps(info,indent=2));print(row['dataset'],row['sample'],stats,flush=True);return info
    with ThreadPoolExecutor(max_workers=a.workers) as pool:results=list(pool.map(run,rows))
    (out/'manifest.json').write_text(json.dumps(dict(status='complete',cases=len(results),parameters=PARAMS,results=results),indent=2))
    with (out/'summary.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=['dataset','sample',*results[0]['statistics']]);w.writeheader()
        for r in results:w.writerow(dict(dataset=r['dataset'],sample=r['sample'],**r['statistics']))
if __name__=='__main__':main()
