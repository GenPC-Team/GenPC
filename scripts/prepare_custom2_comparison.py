"""Freeze completed Custom2 mainline outputs for the requested comparison."""
from pathlib import Path
import hashlib
import json
import shutil

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'comparison/custom_2'
CASES = ['ultron_figurine', 'crimson_nine_tailed_fox', 'nergigante', 'tank']

def sha(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def copy_checked(src, dst):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists():
        assert sha(src) == sha(dst), f'Frozen artifact changed: {dst}'
    else:
        shutil.copy2(src, dst)
    assert sha(src) == sha(dst)
    return str(dst)

def main():
    manifest = dict(dataset='custom_2', case_subdir='.', assets_root=str(ROOT/'comparison'),
                    scope='Four Custom2 cases; Marvel Doom excluded by user; PCN pretrained transfer evaluation',
                    paired_gt_available=True, seed=6145,
                    methods=['PoinTr', 'SnowflakeNet', 'AdaPoinTr', 'ComPC', 'SVDFormer'], cases=[])
    # Validate all final receipts before writing any comparison inputs.
    sources = []
    for sid in CASES:
        run = ROOT/'workspace'/('custom2_ultron_20261112' if sid == 'ultron_figurine' else 'custom2_remaining_20261112')
        case = run/sid
        receipt = (run if sid == 'ultron_figurine' else case)/'completion_status.json'
        status = json.loads(receipt.read_text())
        assert status['status'] == 'complete', f'{sid}: not complete'
        final = case/'fusion/observation_anchored_fused_100k.ply'
        assert sha(final) == status['frozen_prediction_sha256']['fusion']
        partial = ROOT/'data/custom_2'/sid/'partial_data/single_scan'/f'{sid}_partial.ply'
        assert sha(partial) == sha(case/'inputs/partial'/f'{sid}.ply')
        gt = ROOT/'data/custom_2'/sid/'gt_data'/f'{sid}_gt.ply'
        metrics_path = (run if sid == 'ultron_figurine' else case)/'offline_metrics.json'
        metrics = json.loads(metrics_path.read_text())
        assert sha(gt) == sha(Path(metrics['gt']))
        sources.append((sid, case, receipt, final, partial, gt))
    (OUT/'logs').mkdir(parents=True, exist_ok=True)
    for sid, case, receipt, final, partial, gt in sources:
        dest = OUT/sid
        p = copy_checked(partial, dest/'inputs/partial.ply')
        g = copy_checked(gt, dest/'inputs/gt.ply')
        copy_checked(final, dest/'ours/completion.ply')
        texture = case/'fusion/observation_anchored_fused_100k_pixal_texture.ply'
        t = copy_checked(texture, dest/'ours/completion_texture.ply')
        copy_checked(receipt, dest/'ours/completion_status.json')
        (dest/'ours/source.json').write_text(json.dumps(dict(source=str(final), sha256=sha(final),
            completion_receipt=str(receipt), partial_sha256=sha(partial), gt_sha256=sha(gt)), indent=2)+'\n')
        manifest['cases'].append(dict(id=sid, category=sid, partial=p, partial_sha256=sha(partial),
            gt_offline_only=g, ours_source=str(final), ours_visualization_texture=t))
    (OUT/'manifest.json').write_text(json.dumps(manifest, indent=2)+'\n')
    shutil.copy2(ROOT/'comparison/sources.json', OUT/'sources.json')
    print(OUT/'manifest.json')

if __name__ == '__main__':
    main()
