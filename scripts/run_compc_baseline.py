"""Official ComPC optimization, with case-local workspaces and offline GT separation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import open3d as o3d
import torch
from omegaconf import OmegaConf
from comparison_common import assets_folder, case_folder, transform_points


def main():
    p = argparse.ArgumentParser()
    p.add_argument('--root', type=Path, default=Path('comparison'))
    p.add_argument('--sample', required=True)
    args = p.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root/'manifest.json').read_text())
    assets = assets_folder(root, manifest)
    for component, filename in [('unet','diffusion_pytorch_model.safetensors'),
                                 ('vae','diffusion_pytorch_model.safetensors'),
                                 ('image_encoder','model.safetensors'),
                                 ('clip_camera_projection','diffusion_pytorch_model.safetensors')]:
        checkpoint_file=assets/'checkpoints/zero123-xl-diffusers'/component/filename
        if not checkpoint_file.is_file():
            raise FileNotFoundError(f'Finish checkpoint download before optimization: {checkpoint_file}')
    case = next(c for c in manifest['cases'] if c['id'] == args.sample)
    out = case_folder(root, manifest, args.sample)/'ComPC'
    work = out/'optimization'
    work.mkdir(parents=True, exist_ok=True)
    inputs = out/'inputs'
    inputs.mkdir(exist_ok=True)
    shutil.copy2(case['partial'], inputs/(args.sample+'.ply'))
    if case.get('input_transform'):
        cloud = o3d.io.read_point_cloud(case['partial'])
        cloud.points = o3d.utility.Vector3dVector(transform_points(np.asarray(cloud.points), case['input_transform']))
        if cloud.has_normals():
            cloud.normals = o3d.utility.Vector3dVector(np.asarray(cloud.normals) @ np.asarray(case['input_transform']['rotation_row']))
        o3d.io.write_point_cloud(str(inputs/(args.sample+'.ply')), cloud)
    repo = assets/'repos/ComPC'
    config = repo/'configs/redwood.yaml'
    shutil.copy2(config, out/'config.yaml')
    os.environ['COMPC_ZERO123_MODEL'] = str(assets/'checkpoints/zero123-xl-diffusers')
    os.environ['U2NET_HOME'] = str(assets/'checkpoints/rembg')
    sys.path.insert(0, str(repo))
    os.chdir(repo)
    from complete import GUI
    torch.manual_seed(1024)
    torch.cuda.manual_seed(1024)
    np.random.seed(1024)
    random.seed(1024)
    torch.backends.cudnn.deterministic = True
    opt = OmegaConf.load(config)
    metadata = {'method':'ComPC', 'sample':args.sample, 'seed':1024,
                'upstream_config':'configs/redwood.yaml',
                'config':OmegaConf.to_container(opt), 'gt_used':False,
                'coordinate_transform':'identity', 'repo_commit':subprocess.check_output(
                    ['git','rev-parse','HEAD'],cwd=repo,text=True).strip(),
                'partial_sha256':hashlib.sha256(Path(case['partial']).read_bytes()).hexdigest(),
                'checkpoint':os.environ['COMPC_ZERO123_MODEL'],
                'status':'running', 'started_at':time.time()}
    metadata['input_transform'] = case.get('input_transform')
    metadata['intermediate_coordinates'] = 'model input frame; final completion.ply in original frame'
    if case.get('input_transform'):
        metadata['coordinate_transform'] = 'partial-only normalization; exact inverse for completion.ply'
    (out/'run.json').write_text(json.dumps(metadata,indent=2)+'\n')
    start = time.perf_counter()
    gui = GUI(opt, str(work), str(inputs), args.sample)
    gui.train()
    src = work/'completed.ply'
    points = np.asarray(o3d.io.read_point_cloud(str(src)).points)
    if len(points)!=16384 or not np.isfinite(points).all():
        raise ValueError('ComPC produced invalid final point cloud')
    shutil.copy2(src,out/'completion.ply')
    if case.get('input_transform'):
        restored = transform_points(points, case['input_transform'], inverse=True)
        cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(restored))
        o3d.io.write_point_cloud(str(out/'completion.ply'), cloud)
    metadata.update(status='complete', output_points=len(points),
                    inference_seconds=time.perf_counter()-start,
                    output_sha256=hashlib.sha256((out/'completion.ply').read_bytes()).hexdigest())
    (out/'receipt.json').write_text(json.dumps(metadata,indent=2)+'\n')
    (out/'run.json').write_text(json.dumps(metadata,indent=2)+'\n')
    print('Completed', args.sample, metadata['inference_seconds'], flush=True)


if __name__ == '__main__':
    main()
