"""Run official pretrained completion networks on a frozen comparison manifest.

GT paths are deliberately never read here. Official repositories/checkpoints
are external assets under comparison/. Run one model per fresh process to
avoid collisions between upstream packages named models/utils.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import json
import random
import sys
import time
import types
from pathlib import Path

import numpy as np
import open3d as o3d
import torch
import yaml
from easydict import EasyDict
from comparison_common import assets_folder, case_folder, transform_points


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def package(name, path):
    """Load just the requested architecture, bypass unrelated eager imports."""
    module = types.ModuleType(name)
    module.__path__ = [str(path)]
    sys.modules[name] = module


def sample_input(points, count, seed):
    rng = np.random.RandomState(seed)
    ids = rng.permutation(len(points))[:count]
    if len(ids) < count:
        ids = np.concatenate([ids, rng.choice(len(points), count-len(ids), replace=True)])
    return points[ids], ids


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--root', type=Path, default=Path('comparison'))
    parser.add_argument('--method', choices=['PoinTr', 'AdaPoinTr', 'SnowflakeNet', 'SVDFormer'], required=True)
    parser.add_argument('--sample')
    args = parser.parse_args()
    root = args.root.resolve()
    manifest = json.loads((root/'manifest.json').read_text())
    assets = assets_folder(root, manifest)
    seed = manifest['seed']
    torch.manual_seed(seed)
    np.random.seed(seed)
    random.seed(seed)
    torch.backends.cudnn.benchmark = False
    repo_name = args.method if args.method in ('SnowflakeNet', 'SVDFormer') else 'PoinTr'
    repo = assets/'repos'/repo_name
    sys.path.insert(0, str(repo))
    package('models', repo/'models')
    renderer = None
    if args.method == 'SVDFormer':
        config_path = repo/'config_pcn.py'
        config = importlib.import_module('config_pcn').cfg
        model = importlib.import_module('models.SVDFormer').Model(config)
        renderer = importlib.import_module('models.model_utils').PCViews(
            TRANS=-config.NETWORK.view_distance, RESOLUTION=224)
        key = 'model'
    elif args.method == 'SnowflakeNet':
        config_path = repo/'completion/configs/pcn_cd1.yaml'
        config = yaml.safe_load(config_path.read_text())['model']
        model = importlib.import_module('models.model_completion').SnowflakeNet(**config)
        key = 'model'
    else:
        package('utils', repo/'utils')
        package('extensions', repo/'extensions')
        config_path = repo/'cfgs/PCN_models'/f'{args.method}.yaml'
        config = yaml.safe_load(config_path.read_text())['model']
        model_cls = getattr(importlib.import_module('models.'+args.method), args.method)
        model = model_cls(EasyDict(config))
        key = 'base_model'
    checkpoint = assets/'checkpoints'/f'{args.method}_PCN.pth'
    weights = torch.load(checkpoint, map_location='cpu', weights_only=False)
    print('checkpoint keys', list(weights), flush=True)
    state = weights[key]
    state = {k.removeprefix('module.'): v for k, v in state.items()}
    model.load_state_dict(state, strict=True)
    model = model.cuda().eval()
    checkpoint_hash = sha256(checkpoint)
    for row in manifest['cases']:
        sid = row['id']
        if args.sample and sid != args.sample:
            continue
        out = case_folder(root, manifest, sid)/args.method
        out.mkdir(parents=True, exist_ok=True)
        if (out/'receipt.json').exists():
            receipt = json.loads((out/'receipt.json').read_text())
            if receipt['checkpoint_sha256'] == checkpoint_hash and receipt['partial_sha256'] == sha256(row['partial']) and receipt.get('input_transform') == row.get('input_transform') and (out/'completion.ply').exists():
                print('resume', sid, flush=True)
                continue
        torch.manual_seed(seed)
        points = np.asarray(o3d.io.read_point_cloud(row['partial']).points, dtype=np.float32)
        if not len(points) or not np.isfinite(points).all():
            raise ValueError('Invalid partial '+sid)
        model_points = transform_points(points, row.get('input_transform')).astype(np.float32)
        sampled, ids = sample_input(model_points, 2048, seed)
        np.save(out/'input_indices.npy', ids)
        np.save(out/'input_2048.npy', sampled)
        tensor = torch.from_numpy(sampled).unsqueeze(0).cuda()
        torch.cuda.synchronize()
        start = time.perf_counter()
        with torch.inference_mode():
            if renderer is None:
                outputs = model(tensor)
            else:
                depth = renderer.get_img(tensor).unsqueeze(1)
                outputs = model(tensor.contiguous(), depth)
                np.save(out/'self_view_depth.npy', depth.cpu().numpy())
        torch.cuda.synchronize()
        seconds = time.perf_counter()-start
        pred = outputs[-1].squeeze(0).cpu().numpy()
        if pred.ndim != 2 or pred.shape[1] != 3 or not np.isfinite(pred).all():
            raise ValueError('Invalid output '+sid)
        pred = transform_points(pred, row.get('input_transform'), inverse=True)
        cloud = o3d.geometry.PointCloud(o3d.utility.Vector3dVector(pred))
        o3d.io.write_point_cloud(str(out/'completion.ply'), cloud)
        for stage, value in enumerate(outputs):
            np.save(out/f'stage_{stage}.npy', value.squeeze(0).cpu().numpy())
        receipt = dict(method=args.method, sample=sid, input_points=len(points),
                       model_input_points=2048, output_points=len(pred), seed=seed,
                       checkpoint=str(checkpoint), checkpoint_sha256=checkpoint_hash,
                       config=str(config_path), config_sha256=sha256(config_path),
                       partial_sha256=sha256(row['partial']),
                       output_sha256=sha256(out/'completion.ply'),
                       coordinate_transform='identity; dataset coordinates unchanged',
                       input_transform=row.get('input_transform'),
                       intermediate_coordinates='model input frame; final completion.ply in original frame',
                       sampling='seeded permutation of ALL input points, repeat only if fewer than 2048',
                       training_dataset='PCN', inference_seconds=seconds,
                       torch=torch.__version__, gt_used=False)
        if row.get('input_transform'):
            receipt['coordinate_transform'] = 'partial-only normalization; exact inverse for completion.ply'
        (out/'receipt.json').write_text(json.dumps(receipt, indent=2)+'\n')
        print(sid, len(pred), seconds, flush=True)


if __name__ == '__main__':
    main()
