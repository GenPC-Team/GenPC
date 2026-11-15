"""Offline partial-to-completion fidelity; no complete GT or hidden-shape claim."""
from __future__ import annotations

import argparse
import csv
import fcntl
import hashlib
import json
from pathlib import Path

import numpy as np
import open3d as o3d
from fpsample import fps_sampling
from scipy.spatial import cKDTree

from comparison_common import case_folder


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    p = np.asarray(o3d.io.read_point_cloud(str(path)).points, dtype=np.float32)
    if not len(p) or not np.isfinite(p).all():
        raise ValueError(f'Invalid cloud: {path}')
    return p


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--root', type=Path, required=True)
    args = ap.parse_args()
    root = args.root.resolve()
    lock = (root / 'evaluation.lock').open('a')
    fcntl.flock(lock, fcntl.LOCK_EX)
    manifest = json.loads((root / 'manifest.json').read_text())
    assert manifest['paired_gt_available'] is False
    methods = ['ours'] + manifest['methods']
    protocol = dict(name='observed_fidelity_equal_prediction_count_v1',
                    prediction_points=16384, prediction_sampling='FPS', seed=6145,
                    observed_points='all, unchanged, no repetition',
                    direction='partial to prediction only',
                    fidelity_l1='mean nearest Euclidean distance',
                    fidelity_l2_squared='mean squared nearest Euclidean distance',
                    percent='100 * L1 / observed bbox diagonal',
                    alignment='none', gt_used=False)
    keys = ['fidelity_l1_raw', 'fidelity_l2_squared_raw', 'fidelity_l1_percent', 'p95_l1_percent']
    rows = []
    for case in manifest['cases']:
        partial_path = Path(case['partial'])
        partial = read(partial_path)
        diagonal = float(np.linalg.norm(np.ptp(partial.astype(np.float64), axis=0)))
        if diagonal <= 0:
            raise ValueError('Degenerate partial ' + case['id'])
        for method in methods:
            folder = case_folder(root, manifest, case['id']) / method
            pred_path = folder / 'completion.ply'
            if not pred_path.exists() or not (folder / 'receipt.json').exists():
                continue
            hashes = dict(partial_sha256=sha(partial_path), prediction_sha256=sha(pred_path))
            metric_path = folder / 'metrics.json'
            old = json.loads(metric_path.read_text()) if metric_path.exists() else {}
            if old.get('protocol') == protocol and all(old.get(k) == v for k,v in hashes.items()):
                result = old
            else:
                pred = read(pred_path)
                if len(pred) < 16384:
                    raise ValueError('Prediction below fixed count: ' + str(pred_path))
                if len(pred) == 16384:
                    sampled = pred
                else:
                    start = int(np.random.default_rng(6145).integers(len(pred)))
                    sampled = pred[fps_sampling(pred, 16384, start_idx=start)]
                np.save(folder / 'evaluation_fps_16384.npy', sampled)
                distances = cKDTree(sampled).query(partial, workers=1)[0]
                np.save(folder / 'observed_distances.npy', distances)
                result = dict(sample=case['id'], category=case['category'], method=method,
                    output_points=len(pred), observed_points=len(partial),
                    observed_bbox_diagonal=diagonal,
                    fidelity_l1_raw=float(distances.mean()),
                    fidelity_l2_squared_raw=float(np.mean(distances ** 2)),
                    fidelity_l1_percent=float(100 * distances.mean() / diagonal),
                    p95_l1_percent=float(100 * np.quantile(distances, .95) / diagonal),
                    protocol=protocol, **hashes)
                metric_path.write_text(json.dumps(result, indent=2) + '\n')
            rows.append({k: result[k] for k in ['sample','category','method','output_points'] + keys})
            print(method, case['id'], result['fidelity_l1_percent'], flush=True)
    with (root / 'per_sample.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=['sample','category','method','output_points'] + keys)
        writer.writeheader(); writer.writerows(rows)
    summaries = []
    for category in sorted({c['category'] for c in manifest['cases']}) + ['all']:
        expected = sum(category=='all' or c['category']==category for c in manifest['cases'])
        for method in methods:
            rr = [r for r in rows if r['method']==method and (category=='all' or r['category']==category)]
            summaries.append(dict(method=method, category=category, completed=len(rr), expected=expected,
                **{k: float(np.mean([r[k] for r in rr])) if rr else None for k in keys}))
    (root / 'summary.json').write_text(json.dumps(dict(protocol=protocol, results=summaries), indent=2)+'\n')
    lines = ['# '+manifest['dataset']+' observed fidelity', '', manifest['scope'], '',
             'No paired complete GT. These distances measure observed fit, not hidden-shape quality.',
             'Every prediction uses 16384 points; all original partial points are queries.',
             'Fidelity here is L1, expressed as percent of observed bounding-box diagonal.',
             'Raw L1 and squared L2 are also in per_sample.csv; no CD/EMD/MMD reported.', '',
             '| Category | Method | Completed | Mean L1 (%) | Mean per-case p95 (%) |',
             '|---|---|---:|---:|---:|']
    for r in summaries:
        values=[f"{r[k]:.6f}" if r['completed']==r['expected'] else 'pending'
                for k in ['fidelity_l1_percent','p95_l1_percent']]
        lines.append(f"| {r['category']} | {r['method']} | {r['completed']}/{r['expected']} | {' | '.join(values)} |")
    (root / 'RESULTS.md').write_text('\n'.join(lines)+'\n')
    (root / 'verification.json').write_text(json.dumps(dict(expected_cases=len(manifest['cases']),
        methods=methods, evaluated_outputs=len(rows),
        complete_suite=len(rows)==len(manifest['cases'])*len(methods),
        input_output_hashes_checked=True, protocol=protocol), indent=2)+'\n')


if __name__ == '__main__':
    main()
