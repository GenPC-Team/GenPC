"""Freeze verified KITTI/Waymo inputs and latest ours; no inference or GT access."""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from collections import Counter
from pathlib import Path

import numpy as np
import open3d as o3d

from comparison_common import transform_points


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_checked(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if not dst.exists():
        shutil.copy2(src, dst)
    if sha(src) != sha(dst):
        raise ValueError('Existing output differs; refusing overwrite: ' + str(dst))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, default=Path('comparison'))
    ap.add_argument('--source', type=Path, default=Path('workspace/sparse_observation_final'))
    args = ap.parse_args()
    assets, source = args.root.resolve(), args.source.resolve()
    for ds, expected in [('kitti',20), ('waymo',76)]:
        root = assets / ds
        root.mkdir(exist_ok=True)
        (root / 'logs').mkdir(exist_ok=True)
        if (root / 'manifest.json').exists():
            raise FileExistsError('Already prepared: ' + str(root))
        cases=[]
        for original in sorted((source / ds).iterdir()):
            if not original.is_dir():
                continue
            sid=original.name
            completion = json.loads((original / 'completion.json').read_text())
            final=original / 'fusion/observation_anchored_fused_100k.ply'
            assert completion['final_sha256'] == sha(final)
            assert completion['ground_truth_used'] is False
            partial=original / 'inputs/partial' / (sid+'.ply')
            folder=root / sid
            dest=folder / 'inputs/partial.ply'
            copy_checked(partial, dest)
            copy_checked(final, folder / 'ours/completion.ply')
            copy_checked(original/'completion.json', folder/'ours/source_completion.json')
            p=np.asarray(o3d.io.read_point_cloud(str(dest)).points)
            if not len(p) or not np.isfinite(p).all():
                raise ValueError('Invalid partial '+sid)
            center=(p.min(0)+p.max(0))/2
            scale=float(np.ptp(p,axis=0).max())
            rotation=np.diag([1.,-1.,-1.]) if ds=='kitti' else np.eye(3)
            transform=dict(policy='partial_bbox_unit_longest_edge_v1', center=center.tolist(),
                scale=scale, rotation_row=rotation.tolist(),
                formula='model=(original-center) @ rotation_row / scale',
                inverse='original=(model*scale) @ rotation_row.T + center',
                yaw_alignment='none', gt_used=False,
                up_convention='KITTI negative Y to model positive Y via proper X rotation' if ds=='kitti'
                    else 'retain archived Waymo positive-Y-up frame')
            normalized=transform_points(p,transform)
            assert np.allclose(transform_points(normalized,transform,inverse=True),p,atol=1e-12)
            assert np.isclose(np.ptp(normalized,axis=0).max(),1)
            category=('pedestrian' if 'pedestrian' in sid else 'car') if ds=='kitti' else (
                'car' if sid.startswith('CAR_') else 'pedestrian' if sid.startswith('PEDESTRIAN_') else 'other_vehicle')
            receipt=dict(method='ours',sample=sid,source=str(final),source_completion=str(original/'completion.json'),
                source_sha256=sha(final),output_sha256=sha(folder/'ours/completion.ply'),
                partial_sha256=sha(dest),gt_used=False,variant='sparse_observation_final')
            (folder/'ours/receipt.json').write_text(json.dumps(receipt,indent=2)+'\n')
            (folder/'inputs/transform.json').write_text(json.dumps(transform,indent=2)+'\n')
            camera=original/'inputs/camera'/sid/'camera.json'
            if camera.exists():
                copy_checked(camera,folder/'inputs/source_camera.json')
            cases.append(dict(id=sid,category=category,partial=str(dest),partial_sha256=sha(dest),
                original_partial=str(partial),ours_source=str(final),input_transform=transform,
                gt_offline_only=None))
        assert len(cases)==expected,(ds,len(cases))
        manifest=dict(dataset=ds,scope=f'Existing {ds} selected {expected}-case subset, not the full official benchmark',
            paired_gt_available=False,case_subdir='.',assets_root=str(assets),seed=6145,
            methods=['PoinTr','SnowflakeNet','AdaPoinTr','ComPC'],
            categories=dict(Counter(c['category'] for c in cases)),cases=cases)
        (root/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        shutil.copy2(assets/'sources.json',root/'sources.json')
        (root/'README.md').write_text(f'''# {ds} completion comparison

Scope: {expected} frozen cases, {manifest['categories']}. This is the existing
selected subset, not a full official benchmark. Inputs and ours are physical
copies from the verified `workspace/sparse_observation_final` sparse rerun.
The original accepted outputs remain unchanged.

## Methods and input adapter

PoinTr, SnowflakeNet, AdaPoinTr use the same official PCN checkpoints as ScanNet.
ComPC uses the same official redwood configuration (1000 ZFC + 5000 PCE steps).
No category-specific fine-tuning. Pedestrians/other vehicles are out-of-domain
transfer; do not label these category-trained official benchmark results.

All four baselines share a partial-only similarity transform: observed bbox
center, longest extent scaled to one, KITTI negative Y mapped to positive Y
by a proper 180-degree X rotation. Waymo's archived frame is retained.
No GT box, PCA/yaw search, generated semantic image or ours geometry is used.
Final outputs are transformed back to original coordinates. Intermediate
network/ComPC point sets are in the recorded model frame. This is a crop-only
adaptation, not the official PoinTr KITTI box-normalization evaluation setup.

## Evaluation

No paired complete GT. Predictions are uniformly evaluated with 16384 FPS
points (seed 6145); all unmodified partial points are queries. Fidelity-L1
is the mean partial-to-prediction nearest Euclidean distance. Squared-L2 is
also saved. Raw values use the stored input units; they are not automatically
metres. The report uses L1 / observed bbox diagonal ×100 and per-case p95.
This measures observed fit only. A copied partial can score well without
correctly completing hidden geometry. Official PoinTr concatenates its model
input points into the final prediction (models/PoinTr.py); sparse inputs can
therefore have almost zero observed distance without accurate hidden shape.
No CD/EMD is fabricated; MMD is not
computed because no agreed complete reference bank is configured.

## Files

`<sample>/inputs/`: partial and invertible transform.
`<sample>/<method>/`: final PLY, intermediate outputs, receipts, metrics and
red completion / blue partial overlays. `comparison.png` shares view/scale.
`manifest.json`, `sources.json`, `per_sample.csv`, `summary.json`, `RESULTS.md`
and `verification.json` record scope, provenance and completion status.
External code/checkpoints are shared under `comparison/`, not duplicated.
Progress: `pretrained_progress.json`, `compc_progress.json`, `logs/`.
''')
        print(ds,manifest['categories'],flush=True)


if __name__=='__main__':
    main()
