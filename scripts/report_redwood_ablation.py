#!/usr/bin/env python3
"""Offline-only ablation tables and matched-camera qualitative figures."""
import argparse,csv,hashlib,json,sys
from pathlib import Path
import numpy as np
from PIL import Image,ImageDraw
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from src.offline_metrics import evaluate_cd_emd_repeated
from src.pointcloud_io import load_points
from src.multiview_partial_evidence import load_manifest_projectors
from src.diagnostic_view_policy import fixed_six_view_manifest
from src.zbuffer import zbuffer_depth_with_indices

COMPONENTS={
'full':['✓','✓','✓','6','✓','✓'],
'no_prior_agent':['—','✓','✓','6','✓','✓'],
'no_refinement':['✓','—','—','—','—','✓'],
'geometry_only':['✓','Geometry','✓','6','Geometry','✓'],
'no_fusion':['✓','✓','✓','6','✓','—'],
'no_alignment_action':['✓','✓','—','6','✓','✓'],
'single_view_feedback':['✓','✓','✓','1','✓','✓'],
'no_review_rollback':['✓','✓','✓','6','—','✓'],
}

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,default=ROOT/'workspace/ablation_redwood5');a=ap.parse_args();root=a.root.resolve()
    protocol=json.loads((root/'protocol.json').read_text());samples=protocol['samples'];variants=list(protocol['variants'])
    out=root/'offline_evaluation';out.mkdir(exist_ok=True)
    cachepath=out/'metric_cache.json';cache=json.loads(cachepath.read_text()) if cachepath.exists() else {}
    rows=[];missing=[];finals={}
    for variant in variants:
        for sid in samples:
            case=root/variant/sid;receipt=case/'completion.json'
            if not receipt.exists():missing.append(f'{variant}/{sid}');continue
            rec=json.loads(receipt.read_text());final=root/rec['final']
            if hashlib.sha256(final.read_bytes()).hexdigest()!=rec['sha256']:raise ValueError(f'Frozen completion changed: {variant}/{sid}')
            finals[(variant,sid)]=final
            stages={'registration':case/'registration/final/camera1_amplified_registered_100k.ply','refinement':case/'refinement/selected_100k.ply','final':final}
            gt=Path(protocol.get('ground_truth_paths',{}).get(sid,str(ROOT/'data/redwood/gt'/f'{sid}.ply')));gthash=hashlib.sha256(gt.read_bytes()).hexdigest()
            for stage,path in stages.items():
                if not path.exists():continue
                h=hashlib.sha256(path.read_bytes()).hexdigest();key=f'{h}:{gthash}:16384:6145:3'
                if key not in cache:
                    values=evaluate_cd_emd_repeated(path,gt,count=16384,seed=6145,repeats=3)
                    cache[key]={'cd_x100':float(np.mean([v[0] for v in values])*100),'emd_x100':float(np.mean([v[1] for v in values])*100),'emd_std_x100':float(np.std([v[1] for v in values])*100)}
                    cachepath.write_text(json.dumps(cache,indent=2))
                rows.append({'variant':variant,'sample':sid,'stage':stage,**cache[key],'sha256':h,'path':str(path.relative_to(root))})
            print('METRICS',variant,sid,flush=True)
    fields=['variant','sample','stage','cd_x100','emd_x100','emd_std_x100','sha256','path']
    with (root/'per_sample_metrics.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=fields);w.writeheader();w.writerows(rows)
    text=[f"# {protocol.get('dataset_label','Redwood5')} {protocol.get('study_label','difficult-subset ablation')}",'',f'Completed {len(finals)}/{len(samples)*len(variants)} configurations.','',
          protocol.get('selection_description','Samples were fixed before ablation results using descending average ranks of archived Full CD/EMD; higher CD breaks ties. This is a difficult-subset pilot, not an unbiased full-dataset average.'),
          '', 'CD-L1 and approximate EMD ×100; 16384 FPS points, seed 6145, three EMD repeats. GT is used only in this separate offline report. No GT alignment, selection of candidates, or stopping.', '',
          '| Variant | Prior agent¹ | Refinement planner | Alignment action² | Feedback views³ | Candidate review | Fusion | CD↓ | EMD↓ |',
          '|---|---|---|---|---|---|---|---:|---:|']
    averages=[]
    for v in variants:
        rr=[r for r in rows if r['variant']==v and r['stage']=='final'];complete=len(rr)==len(samples)
        cd=float(np.mean([r['cd_x100'] for r in rr])) if complete else None;emd=float(np.mean([r['emd_x100'] for r in rr])) if complete else None
        averages.append({'variant':v,'prior_agent':COMPONENTS[v][0],'refinement_planner':COMPONENTS[v][1],'alignment_action':COMPONENTS[v][2],'feedback_views':COMPONENTS[v][3],'candidate_review':COMPONENTS[v][4],'fusion':COMPONENTS[v][5],'completed':len(rr),'cd_x100':cd,'emd_x100':emd})
        text.append('| '+' | '.join([v,*COMPONENTS[v],f'{cd:.4f}' if complete else 'pending',f'{emd:.4f}' if complete else 'pending'])+' |')
    text+=['','¹ All geometry ablations share the frozen accepted prior and historical prior provenance. The no-prior-agent row uses a fresh single short-prompt Image Gen draw, with no interpretation/review/retry; provider seed is unknown. This unpaired comparison includes generation randomness and historical selection, and does not isolate a pure causal agent effect.',
           '² The fixed initial registration is retained in every variant. This column concerns only refinement-time alignment.',
           '³ Single-view feedback uses one view for planning/review/correspondence; six-view geometric audits remain. Local part lifting uses one source/target window instead of two. Synthetic auxiliary views add evidence presentations, not new scans.',
           '','Geometry-only uses a fixed residual-first local nearest-surface/rigid/RBF, alignment, posterior, observation-field schedule and geometric descent under the same integrity gates. No-review removes candidate quality vetoes and semantic candidate review; finite/count checks, solver domain restrictions and correspondence validity remain. Completion planning/audit is retained.','']
    for sid in samples:
        text += [f'## {sid}','','| Variant | CD↓ | EMD↓ |','|---|---:|---:|']
        for v in variants:
            rr=next((r for r in rows if r['variant']==v and r['sample']==sid and r['stage']=='final'),None)
            text.append(f"| {v} | {rr['cd_x100']:.4f} | {rr['emd_x100']:.4f} |" if rr else f'| {v} | pending | pending |')
    efforts=[]
    for variant in variants:
        for sid in samples:
            if (variant,sid) not in finals:continue
            report_path=root/variant/sid/'refinement/report.json'
            report=json.loads(report_path.read_text()) if report_path.exists() else {}
            trace=report.get('trace',[])
            efforts.append({'variant':variant,'sample':sid,'rounds':len(trace),
                'accepted_updates':sum(bool(t.get('accepted')) for t in trace),
                'reviewed_candidates':sum(len(t.get('candidates',[])) for t in trace),
                'alignment_proposals':sum(t.get('plan',{}).get('decision',{}).get('action')=='REFINE_ALIGNMENT' for t in trace),
                'stop_reason':report.get('stop_reason','no refinement'),
                'shares_full_refinement':variant=='no_fusion'})
    if efforts:
        with (root/'iteration_effort.csv').open('w') as f:
            writer=csv.DictWriter(f,fieldnames=list(efforts[0]));writer.writeheader();writer.writerows(efforts)
    text += ['', '## Actual iteration effort', '',
             'Maximum budget is shared, but actual stopping and candidate counts differ. Candidate counts include deterministic ablation acceptance, not necessarily MLLM calls. No-fusion reuses the exact Full trajectory.', '',
             '| Variant | Finished cases | Mean rounds | Mean accepted updates |', '|---|---:|---:|---:|']
    for variant in variants:
        records=[x for x in efforts if x['variant']==variant]
        if records:
            text.append(f"| {variant} | {len(records)} | {np.mean([x['rounds'] for x in records]):.2f} | {np.mean([x['accepted_updates'] for x in records]):.2f} |")
    (root/'RESULTS.md').write_text('\n'.join(text)+'\n');(root/'summary.json').write_text(json.dumps({'complete':not missing,'missing':missing,'averages':averages,'protocol':protocol['metric_count']},indent=2))
    with (root/'variant_table.csv').open('w') as f:
        w=csv.DictWriter(f,fieldnames=list(averages[0]));w.writeheader();w.writerows(averages)
    # All visual comparisons use one fixed camera manifest, common depth scale,
    # 512-square canvas and deterministic display subset. No recentering per method.
    figure=root/'figures';figure.mkdir(exist_ok=True)
    for sid in samples:
        available=[v for v in variants if (v,sid) in finals]
        if not available:continue
        shared=root/'shared'/sid;mp=figure/f'{sid}_render_manifest.json';mp.write_text(json.dumps(fixed_six_view_manifest(json.loads((shared/'diagnostics/render/render_manifest.json').read_text())),indent=2))
        views=load_manifest_projectors(mp);partial=load_points(shared/'inputs/partial'/f'{sid}.ply')
        clouds=[partial]+[load_points(finals[(v,sid)]) for v in available];labels=['Partial']+available
        board=Image.new('RGB',(512*len(clouds),548*len(views)),'white');draw=ImageDraw.Draw(board)
        for vi,view in enumerate(views):
            combined=np.concatenate([view.project(c)[1] for c in clouds]);near,far=np.quantile(combined,[.01,.99])
            for ci,(cloud,label) in enumerate(zip(clouds,labels)):
                uv,depth=view.project(cloud);z,mask,_=zbuffer_depth_with_indices(uv,depth,view.image_shape,1)
                shade=np.clip((z-near)/max(far-near,1e-8),0,1)
                rgb=np.full((512,512,3),250,dtype=np.uint8);base=np.array([45,105,230] if ci==0 else [230,80,80])
                colors=base[None,None,:]*(.65+.35*shade[:,:,None])+255*(.35-.35*shade[:,:,None]);rgb[mask]=colors[mask].astype(np.uint8)
                panel=Image.fromarray(rgb);panel.save(figure/f'{sid}_{label}_view{vi}.png');board.paste(panel,(ci*512,vi*548+36));draw.text((ci*512+8,vi*548+8),f'{sid} / {label} / view {vi}',fill='black')
        board.save(figure/f'{sid}_variants.png')
    print('REPORT',root/'RESULTS.md','missing',len(missing),flush=True)
if __name__=='__main__':main()
