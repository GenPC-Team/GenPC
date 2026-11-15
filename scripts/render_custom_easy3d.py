"""Render the selected Custom7 paper grid using native Easy3D SPHERE size 4."""
from pathlib import Path
import os, subprocess,json,hashlib,argparse
import pymupdf
import numpy as np
import open3d as o
from PIL import Image,ImageDraw,ImageFont
from matplotlib.font_manager import findfont, FontProperties
root=Path(__file__).resolve().parents[1]
base=root/'comparison/custom/paper_figure'
ap=argparse.ArgumentParser()
ap.add_argument('--manifest',type=Path,default=base/'manifest.json')
ap.add_argument('--output-dir',type=Path,default=base/'easy3d_sphere4')
ap.add_argument('--stem',default='custom7_comparison_sphere4')
args=ap.parse_args()
out=args.output_dir;out.mkdir(parents=True,exist_ok=True)
manifest=json.loads(args.manifest.read_text())
ncols=len(manifest['columns']);nrows=len(manifest['sources'])
renderer=root/'comparison/tools/easy3d_spheres/build/sphere_render'
env={**os.environ,'DISPLAY':':97','LIBGL_ALWAYS_SOFTWARE':'1',
     'LD_LIBRARY_PATH':str(root/'comparison/tools/xvfb/root/usr/lib/x86_64-linux-gnu')+':'+os.environ.get('LD_LIBRARY_PATH','')}
canvas=Image.new('RGB',(600*ncols,600*nrows+70),'white')
draw=ImageDraw.Draw(canvas)
font_path=root/'comparison/tools/paper_fonts/usr/share/fonts/opentype/urw-base35/NimbusRoman-Bold.otf'
font=ImageFont.truetype(str(font_path),63)
for col,name in enumerate(manifest['columns']):
    pass  # Method headings are embedded as vector text in the PDF below.
for row,rec in enumerate(manifest['sources']):
    az,el=np.deg2rad(rec['view'])
    right=np.array([np.cos(az),0,-np.sin(az)])
    up=np.array([-np.sin(el)*np.sin(az),np.cos(el),-np.sin(el)*np.cos(az)])
    basis=np.asarray(rec['basis']) if 'basis' in rec else np.stack([right,up,np.cross(right,up)],axis=1)
    clouds=[o.io.read_point_cloud(p) for p in rec['paths']]
    xyz=[np.asarray(c.points) for c in clouds]
    center=(xyz[0].min(0)+xyz[0].max(0))/2
    bounds=np.asarray(rec['bounds'])
    mid=bounds.mean(0);half=(bounds[1]-bounds[0]).max()/2
    for col,(name,cloud,points) in enumerate(zip(manifest['columns'],clouds,xyz)):
        ids=np.random.default_rng(6145).choice(len(points),min(12000,len(points)),replace=False)
        xyz_view=(points[ids]-center)@basis
        xyz_view[:,:2]-=mid
        xyz_view/=half
        colors=np.asarray(cloud.colors)[ids] if name=='Ours' else np.tile(
            np.array([48,48,48] if name=='Input' else [116,173,209])/255.,(len(ids),1))
        display=o.geometry.PointCloud(o.utility.Vector3dVector(xyz_view))
        display.colors=o.utility.Vector3dVector(colors)
        stem=rec['sample']+'_'+name
        if name=='GT' and rec.get('gt_mesh'):
            stem+='_mesh'
            mesh=o.io.read_triangle_mesh(rec['gt_mesh'])
            vertices=(np.asarray(mesh.vertices)-center)@basis
            vertices[:,:2]-=mid;vertices/=half
            mesh.vertices=o.utility.Vector3dVector(vertices)
            mesh.compute_vertex_normals()
            ply=out/(stem+'.ply');png=out/(stem+'.png')
            o.io.write_triangle_mesh(str(ply),mesh)
        else:
            ply=out/(stem+'.ply');png=out/(stem+'.png')
            o.io.write_point_cloud(str(ply),display)
        if not png.exists():
            with (out/(stem+'.log')).open('w') as f:
                subprocess.run([str(renderer),str(ply),str(png)],env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        canvas.paste(Image.open(png).convert('RGB'),(col*600,70+row*600))
    print(rec['sample'],flush=True)
canvas.save(out/(args.stem+'.png'))
pdf=pymupdf.open()
page=pdf.new_page(width=canvas.width*72/300,height=canvas.height*72/300)
page.insert_image(page.rect,filename=str(out/(args.stem+'.png')))
page.insert_font(fontname='NimbusRomanBold',fontfile=str(font_path))
heading_font=pymupdf.Font(fontfile=str(font_path))
for col,name in enumerate(manifest['columns']):
    size=19.0/1260.0*page.rect.width
    text_width=heading_font.text_length(name,fontsize=size)
    page.insert_text((col*144+72-text_width/2,12.8),name,fontname='NimbusRomanBold',fontsize=size)
pdf.save(out/(args.stem+'.pdf'),deflate=True)
page.get_pixmap(matrix=pymupdf.Matrix(300/72,300/72)).save(out/(args.stem+'.png'))
pdf.close()
manifest.update(renderer='Easy3D PointsDrawable::SPHERE',point_size=4,cell_resolution=[600,600],display_points=12000,renderer_sha256=hashlib.sha256(renderer.read_bytes()).hexdigest())
(out/'manifest.json').write_text(json.dumps(manifest,indent=2))
