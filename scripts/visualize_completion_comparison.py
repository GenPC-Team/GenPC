"""Offline matched-view plots and colored partial/completion PLY overlays."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
import open3d as o3d
from comparison_common import case_folder, transform_points


def read(path):
    return np.asarray(o3d.io.read_point_cloud(str(path)).points)


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',type=Path,default=Path('comparison'))
    ap.add_argument('--sample')
    args=ap.parse_args();root=args.root.resolve()
    manifest=json.loads((root/'manifest.json').read_text())
    methods=['ours']+manifest['methods']
    for case in manifest['cases']:
        sid=case['id']
        if args.sample and sid!=args.sample:continue
        folder=case_folder(root, manifest, sid)
        partial=read(Path(case['partial']))
        arrays=[partial]
        names=['Partial']
        texture_colors=None
        if case.get('ours_visualization_texture'):
            texture=o3d.io.read_point_cloud(case['ours_visualization_texture'])
            geometry=read(folder/'ours/completion.ply')
            if not texture.has_colors() or not np.array_equal(np.asarray(texture.points),geometry):
                raise ValueError('Texture must preserve evaluated geometry: '+sid)
            texture_colors=np.asarray(texture.colors)
        for method in methods:
            p=folder/method/'completion.ply'
            names.append(method)
            if not p.exists():
                arrays.append(None);continue
            pred=read(p);arrays.append(pred)
            combined=o3d.geometry.PointCloud(o3d.utility.Vector3dVector(np.concatenate([pred,partial])))
            combined.colors=o3d.utility.Vector3dVector(np.concatenate([
                np.tile([0.85,0.25,0.25],(len(pred),1)),
                np.tile([0.15,0.35,0.95],(len(partial),1))]))
            o3d.io.write_point_cloud(str(p.parent/'completion_red_partial_blue.ply'),combined)
        if case.get('gt_offline_only'):
            names.append('GT (offline only)');arrays.append(read(Path(case['gt_offline_only'])))
        # All methods share the input-only display frame, including negative-Y-up LiDAR.
        arrays = [transform_points(a, case.get('input_transform')) if a is not None else None for a in arrays]
        center=(arrays[0].min(0)+arrays[0].max(0))/2
        views=[(30.,20.),(120.,20.)]
        fig,axes=plt.subplots(2,len(names),figsize=(3*len(names),6))
        for row,(az,el) in enumerate(views):
            az,el=np.deg2rad([az,el])
            right=np.array([np.cos(az),0,-np.sin(az)])
            up=np.array([-np.sin(el)*np.sin(az),np.cos(el),-np.sin(el)*np.cos(az)])
            basis=np.stack([right,up],1)
            projected=[(a-center)@basis if a is not None else None for a in arrays]
            all_xy=np.concatenate([a for a in projected if a is not None]);radius=np.max(np.abs(all_xy))*1.05
            for col,(name,xy) in enumerate(zip(names,projected)):
                ax=axes[row,col];ax.set_aspect('equal');ax.set_xlim(-radius,radius);ax.set_ylim(-radius,radius);ax.axis('off')
                ax.set_title(name if row==0 else f'Azimuth {views[row][0]:g}°',fontsize=9)
                if xy is None:
                    ax.text(0,0,'pending',ha='center');continue
                rng=np.random.default_rng(6145);ids=rng.choice(len(xy),min(12000,len(xy)),replace=False)
                color='#4b75d8' if col==0 else '#777777' if name=='GT (offline only)' else '#d95c59'
                if name=='ours' and texture_colors is not None:
                    # Paint distant points first, so nearer surface colors remain visible.
                    direction=np.cross(right,up)
                    ids=ids[np.argsort((arrays[col][ids]-center)@direction)]
                    color=texture_colors[ids]
                ax.scatter(xy[ids,0],xy[ids,1],s=.3,c=color,rasterized=True)
        note = 'GT visualization is offline only' if case.get('gt_offline_only') else 'no paired complete GT'
        fig.suptitle(sid+' — shared camera, scale and origin; '+note,fontsize=11)
        fig.tight_layout();fig.savefig(folder/'comparison.png',dpi=140);plt.close(fig)
        (folder/'visualization.json').write_text(json.dumps({'projection':'orthographic','world_up_convention':[0,1,0],
            'azimuth_elevation_degrees':views,'shared_center':center.tolist(),'limits':'shared across every method per view',
            'seed':6145,'ours_texture':case.get('ours_visualization_texture'),'gt_for_offline_visualization_only':True,
            'gt_shown':bool(case.get('gt_offline_only')),
            'display_transform':case.get('input_transform')},indent=2)+'\n')
        print(sid,flush=True)


if __name__=='__main__':
    main()
