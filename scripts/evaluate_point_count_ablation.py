"""Offline paired native-output-count ablation; originals are never modified."""
from __future__ import annotations

import argparse
import csv
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import open3d as o3d
import torch
from fpsample import fps_sampling

from evaluate_completion_comparison import Completionloss, points, sample, sha


def dump(path, value):
    path.write_text(json.dumps(value, indent=2) + '\n')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('comparison'))
    args = parser.parse_args()
    root = args.root.resolve()
    out = root / 'point_count_ablation'
    out.mkdir(exist_ok=True)
    manifest_path = out / 'manifest.json'
    protocol = dict(native_points=16384, evaluation_points=2048,
                    prediction_seed=6145, gt_seed=6146, emd_repeats=3,
                    scale=100, alignment='none', normalization='none',
                    downsampling='FPS; independent seeded start at each stage')
    if not manifest_path.exists():
        cases = []
        for case in json.loads((root / 'manifest.json').read_text())['cases']:
            folder = root / 'scannet' / case['id']
            pred = folder / 'ours/completion.ply'
            metric = folder / 'ours/metrics.json'
            if not pred.exists() or not metric.exists():
                continue
            gt = Path(case['gt_offline_only'])
            cases.append(dict(id=case['id'], category=case['category'],
                              prediction=str(pred), gt=str(gt),
                              prediction_sha256=sha(pred), gt_sha256=sha(gt)))
        if not cases:
            raise RuntimeError('No completed paired cases')
        dump(manifest_path, dict(created_utc=datetime.now(timezone.utc).isoformat(),
                                protocol=protocol, cases=cases))
    frozen = json.loads(manifest_path.read_text())
    assert frozen['protocol'] == protocol
    shutil.copy2(__file__, out / Path(__file__).name)
    cd_loss = Completionloss(loss_func='cd_l1')
    emd_loss = Completionloss(loss_func='emd')
    rows = []
    for case in frozen['cases']:
        pred_path, gt_path = Path(case['prediction']), Path(case['gt'])
        assert sha(pred_path) == case['prediction_sha256']
        assert sha(gt_path) == case['gt_sha256']
        dest = out / case['id']
        dest.mkdir(exist_ok=True)
        result_path = dest / 'metrics.json'
        if result_path.exists():
            result = json.loads(result_path.read_text())
        else:
            cloud = o3d.io.read_point_cloud(str(pred_path))
            pred = np.asarray(cloud.points, dtype=np.float32)
            assert len(pred) >= protocol['native_points']
            start = int(np.random.default_rng(6145).integers(len(pred)))
            idx = fps_sampling(pred, 16384, start_idx=start)
            reduced = cloud.select_by_index(idx.tolist())
            # Open3D selection sorts indices; explicitly retain FPS order for
            # reproducible second-stage seeded sampling, including RGB/normals.
            reduced.points = o3d.utility.Vector3dVector(np.asarray(cloud.points)[idx])
            if cloud.has_colors():
                reduced.colors = o3d.utility.Vector3dVector(np.asarray(cloud.colors)[idx])
            if cloud.has_normals():
                reduced.normals = o3d.utility.Vector3dVector(np.asarray(cloud.normals)[idx])
            target = dest / 'ours_16384.ply'
            assert o3d.io.write_point_cloud(str(target), reduced)
            np.save(dest / 'source_indices_16384.npy', idx)
            pred16 = points(target)
            assert len(pred16) == 16384
            assert np.array_equal(pred16, pred[idx])
            gt_eval = sample(points(gt_path), 2048, 6146)
            cached_gt = root / 'scannet' / case['id'] / 'evaluation/gt_fps.npy'
            assert np.array_equal(gt_eval, np.load(cached_gt))
            np.save(dest / 'gt_2048.npy', gt_eval)
            gt_tensor = torch.from_numpy(gt_eval).unsqueeze(0).cuda()
            arms = {}
            for name, arr in [('ours_100000', pred), ('ours_16384', pred16),
                              ('PoinTr_16384', points(root / 'scannet' / case['id'] / 'PoinTr/completion.ply'))]:
                sampled = sample(arr, 2048, 6145)
                np.save(dest / (name + '_evaluation_2048.npy'), sampled)
                tensor = torch.from_numpy(sampled).unsqueeze(0).cuda()
                with torch.inference_mode():
                    cd = float(cd_loss.get_loss(gen=tensor, gt=gt_tensor).item()) * 100
                    emd = [float(emd_loss.get_loss(gen=tensor, gt=gt_tensor).item()) * 100
                           for _ in range(3)]
                arms[name] = dict(cd_l1_x100=cd, emd_x100=float(np.mean(emd)),
                                  emd_repeats_x100=emd, native_points=len(arr))
            baseline = json.loads((pred_path.parent / 'metrics.json').read_text())
            assert baseline['prediction_sha256'] == sha(pred_path)
            assert baseline['gt_sha256'] == sha(gt_path)
            assert abs(arms['ours_100000']['cd_l1_x100'] - baseline['cd_l1_x100']) < 1e-5
            result = dict(sample=case['id'], category=case['category'], arms=arms,
                          source=case, reduced_sha256=sha(target),
                          baseline_emd_difference=arms['ours_100000']['emd_x100'] - baseline['emd_x100'])
            dump(result_path, result)
        assert sha(pred_path) == case['prediction_sha256']
        assert sha(dest / 'ours_16384.ply') == result['reduced_sha256']
        for name, values in result['arms'].items():
            rows.append(dict(sample=case['id'], category=case['category'], method=name,
                             **{k: values[k] for k in ['native_points', 'cd_l1_x100', 'emd_x100']}))
        print(case['id'], result['arms'], flush=True)
    with (out / 'per_sample.csv').open('w') as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    means = []
    for category in sorted({c['category'] for c in frozen['cases']}) + ['all']:
        for method in ['ours_100000', 'ours_16384', 'PoinTr_16384']:
            rr = [r for r in rows if r['method'] == method and
                  (category == 'all' or r['category'] == category)]
            means.append(dict(category=category, method=method, count=len(rr),
                              **{k: float(np.mean([r[k] for r in rr]))
                                 for k in ['cd_l1_x100', 'emd_x100']}))
    dump(out / 'summary.json', dict(protocol=protocol, results=means,
         paired_cases=len(frozen['cases']),
         categories=dict(Counter(c['category'] for c in frozen['cases'])),
         originals_hash_verified=True))
    lines = ['# Output point-count ablation', '',
             'Frozen completed subset; identical cases and 2048-point GT in every arm.',
             'All metrics use 2048 FPS points, CD-L1 ×100 and EMD ×100 (three repeats).',
             '100k→16384→2048 uses an independently seeded FPS start at each stage.',
             'Differences reflect resampling, not geometry refinement. Original outputs unchanged.', '',
             '| Category | Method | Cases | CD | EMD |', '|---|---|---:|---:|---:|']
    lines += [f"| {r['category']} | {r['method']} | {r['count']} | {r['cd_l1_x100']:.6f} | {r['emd_x100']:.6f} |" for r in means]
    lines += ['', 'Per-case metrics: [per_sample.csv](per_sample.csv).',
              'Each case includes the 16384-point PLY, original indices and evaluation arrays.', '']
    (out / 'RESULTS.md').write_text('\n'.join(lines))
    print(json.dumps(means, indent=2), flush=True)


if __name__ == '__main__':
    main()
