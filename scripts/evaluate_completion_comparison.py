"""Offline, equal-count CD-L1/EMD evaluation of frozen baseline predictions."""
from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
import shutil
import sys
from pathlib import Path

import numpy as np
import open3d as o3d
import torch
from fpsample import fps_sampling

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from utils.loss_util import Completionloss
from comparison_common import case_folder


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def points(path):
    p = np.asarray(o3d.io.read_point_cloud(str(path)).points, dtype=np.float32)
    if not len(p) or not np.isfinite(p).all():
        raise ValueError(str(path))
    return p


def sample(p, n, seed):
    # Independent RNG streams keep GT sampling identical across all methods.
    start = int(np.random.default_rng(seed).integers(len(p)))
    return p[fps_sampling(p, n, start_idx=start)]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', type=Path, default=Path('comparison'))
    ap.add_argument('--count', type=int, default=2048)
    args = ap.parse_args()
    root = args.root.resolve()
    evaluation_lock = (root/'evaluation.lock').open('a')
    fcntl.flock(evaluation_lock, fcntl.LOCK_EX)
    manifest = json.loads((root/'manifest.json').read_text())
    categories = sorted({c['category'] for c in manifest['cases']})
    methods = ['ours']+manifest['methods']
    protocol = {'name':'equal_count_cd_l1_emd_v1', 'points':args.count,
                'seed':6145, 'emd_repeats':3, 'scale':100,
                'gt_fps_seed':6146, 'alignment':'none',
                'coordinates':'original dataset coordinates; no GT normalization'}
    cd_loss = Completionloss(loss_func='cd_l1')
    emd_loss = Completionloss(loss_func='emd')
    rows = []
    for case in manifest['cases']:
        sid = case['id']
        # Freeze newly finished mainline results only after their completion receipt.
        ours = case_folder(root, manifest, sid)/'ours/completion.ply'
        source = Path(case['ours_source']) if case.get('ours_source') else None
        if not ours.exists() and source is not None and source.is_file() and (source.parent.parent/'completion.json').is_file():
            ours.parent.mkdir(parents=True, exist_ok=True)
            temporary = ours.with_suffix('.pending')
            shutil.copy2(source, temporary)
            if sha(temporary) != sha(source):
                raise ValueError('Source changed during copy: '+sid)
            temporary.replace(ours)
            (ours.parent/'source.json').write_text(json.dumps({'source':str(source),
                'sha256':sha(ours),'completion_receipt':str(source.parent.parent/'completion.json')},indent=2)+'\n')
        gt_path = Path(case['gt_offline_only'])
        gt = points(gt_path)
        if len(gt) < args.count:
            raise ValueError(f'{sid}: GT has fewer than fixed {args.count} points')
        gt_sample = sample(gt, args.count, 6146)
        sample_dir = case_folder(root, manifest, sid)/'evaluation'
        sample_dir.mkdir(exist_ok=True)
        np.save(sample_dir/'gt_fps.npy', gt_sample)
        gt_tensor = torch.from_numpy(gt_sample).unsqueeze(0).cuda()
        for method in methods:
            folder = case_folder(root, manifest, sid)/method
            prediction = folder/'completion.ply'
            if not prediction.exists():
                continue
            metric_path = folder/'metrics.json'
            hashes = {'prediction_sha256':sha(prediction), 'gt_sha256':sha(gt_path)}
            old = json.loads(metric_path.read_text()) if metric_path.exists() else {}
            if old.get('protocol') == protocol and all(old.get(k)==v for k,v in hashes.items()):
                result = old
            else:
                pred = points(prediction)
                if len(pred) < args.count:
                    raise ValueError(f'{method}/{sid}: output below fixed count')
                pred_sample = sample(pred, args.count, 6145)
                np.save(folder/'evaluation_fps.npy', pred_sample)
                tensor = torch.from_numpy(pred_sample).unsqueeze(0).cuda()
                with torch.inference_mode():
                    cd = float(cd_loss.get_loss(gen=tensor, gt=gt_tensor).item())*100
                    emds = [float(emd_loss.get_loss(gen=tensor,gt=gt_tensor).item())*100 for _ in range(3)]
                result = {'sample':sid,'category':case['category'],'method':method,
                          'cd_l1_x100':cd,'emd_x100':float(np.mean(emds)),
                          'emd_repeats_x100':emds,'output_points':len(pred),
                          'protocol':protocol,**hashes}
                metric_path.write_text(json.dumps(result,indent=2)+'\n')
            rows.append({k:result[k] for k in ['sample','category','method','cd_l1_x100','emd_x100','output_points']})
            print(method,sid,result['cd_l1_x100'],result['emd_x100'],flush=True)
    with (root/'per_sample.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=['sample','category','method','cd_l1_x100','emd_x100','output_points'])
        w.writeheader();w.writerows(rows)
    summaries=[]
    for method in methods:
        for category in categories+['all']:
            rr=[r for r in rows if r['method']==method and (category=='all' or r['category']==category)]
            expected=sum(category=='all' or c['category']==category for c in manifest['cases'])
            summaries.append({'method':method,'category':category,'completed':len(rr),'expected':expected,
                              'cd_l1_x100':float(np.mean([r['cd_l1_x100'] for r in rr])) if rr else None,
                              'emd_x100':float(np.mean([r['emd_x100'] for r in rr])) if rr else None})
    (root/'summary.json').write_text(json.dumps({'protocol':protocol,'scope':manifest['scope'],'results':summaries},indent=2)+'\n')
    lines=['# Comparison results', '', manifest['scope'], '',
           f'CD-L1 ×100 and EMD ×100; both lower is better. Fixed {args.count}-point FPS;',
           'EMD averaged over three repeats. No GT alignment or normalization.', '']
    for category in categories+['all']:
        lines += ['## '+category, '', '| Method | Completed | CD | EMD |', '|---|---:|---:|---:|']
        for method in methods:
            r=next(r for r in summaries if r['category']==category and r['method']==method)
            cells=[method,f"{r['completed']}/{r['expected']}"]
            # Avoid comparing averages over different incomplete subsets.
            cells.extend(f"{r[k]:.4f}" if r['completed']==r['expected'] else 'pending'
                         for k in ['cd_l1_x100','emd_x100'])
            lines.append('| '+' | '.join(cells)+' |')
        lines.append('')
    lines += ['', 'Per-case metrics: [per_sample.csv](per_sample.csv).',
              'Protocols, exclusions and checkpoint provenance: [README.md](README.md).', '']
    (root/'RESULTS.md').write_text('\n'.join(lines))
    verification={'expected_cases':len(manifest['cases']),'methods':methods,
                  'evaluated_outputs':len(rows),
                  'expected_outputs':len(manifest['cases'])*len(methods),
                  'complete_suite':len(rows)==len(manifest['cases'])*len(methods),
                  'prediction_and_gt_hashes_checked':True,'protocol':protocol,
                  'per_method':{m:sum(r['method']==m for r in rows) for m in methods}}
    (root/'verification.json').write_text(json.dumps(verification,indent=2)+'\n')


if __name__ == '__main__':
    main()
