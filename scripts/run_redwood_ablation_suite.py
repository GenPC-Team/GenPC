#!/usr/bin/env python3
"""Run opt-in Redwood ablations from a frozen protocol; never uses GT for inference."""
import argparse,csv,hashlib,json,os,shutil,subprocess,sys,time
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor,as_completed
ROOT=Path(__file__).resolve().parents[1]
PYTHON=Path('/home/chenrui/miniconda3/envs/genpc/bin/python')

def run(cmd,log,env):
    log.parent.mkdir(parents=True,exist_ok=True)
    log.with_suffix('.command.json').write_text(json.dumps([str(x) for x in cmd],indent=2))
    with log.open('a') as f:
        subprocess.run([str(x) for x in cmd],cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,default=ROOT/'workspace/ablation_redwood5');ap.add_argument('--gpu',default='1');ap.add_argument('--workers',type=int,default=2);ap.add_argument('--variants',nargs='+',default=['full','no_refinement','geometry_only','no_alignment_action','single_view_feedback','no_review_rollback']);a=ap.parse_args()
    root=a.root.resolve();p=json.loads((root/'protocol.json').read_text());env=os.environ.copy();env.update(CUDA_VISIBLE_DEVICES=a.gpu,OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2')
    def task(variant,sid):
        case=root/variant/sid;case.mkdir(parents=True,exist_ok=True)
        adopted_path=root/'adopted_refinements.json'
        if adopted_path.is_file():
            import psutil
            adopted=json.loads(adopted_path.read_text()).get(str(case/'refinement'))
            if adopted:
                try:
                    process=psutil.Process(adopted['pid'])
                    if abs(process.create_time()-adopted['created'])<1:process.wait()
                except psutil.NoSuchProcess:pass
        if (case/'completion.json').exists():return f'{variant}/{sid}: already complete'
        shared=root/('no_prior_upstream' if variant=='no_prior_agent' else 'shared')/sid
        for name in ['inputs','prior_generation','registration','diagnostics']:
            shutil.copytree(shared/name,case/name,dirs_exist_ok=True)
        if variant!='no_refinement':
            ref=case/'refinement'
            cmd=[PYTHON,ROOT/'scripts/run_semantic_refinement_continuation.py','--case-dir',shared,'--output-dir',ref,'--autonomous','--rounds',str(p['max_rounds']),'--views','6','--reasoning-effort','low','--gpt-model','gpt-6-astra','--ablation','full' if variant=='no_prior_agent' else variant]
            if ref.exists():cmd.append('--resume')
            if not (ref/'artifacts.json').is_file():
                run(cmd,case/'logs/refinement.log',env)
            prior=ref/'selected_100k.ply';manifest=ref/'render_manifest.json'
        else:
            prior=case/'registration/final/camera1_amplified_registered_100k.ply'
        # Match the accepted pipeline: original four-view diagnostics for fusion;
        # six-view feedback is used only inside refinement.
        manifest=case/'diagnostics/render/render_manifest.json'
        run([PYTHON,ROOT/'scripts/run_observation_anchored_fusion.py','--posterior',prior,'--partial',case/'inputs/partial'/f'{sid}.ply','--multiview-manifest',manifest,'--output-dir',case/'fusion','--mode','continuous','--carrier-colors-from',case/'inputs/pixal'/sid/'pixal3d_sampled_100k.ply'],case/'logs/fusion.log',env)
        final=case/'fusion/observation_anchored_fused_100k.ply'
        (case/'completion.json').write_text(json.dumps({'variant':variant,'sample':sid,'final':str(final.relative_to(root)),'sha256':hashlib.sha256(final.read_bytes()).hexdigest(),'ground_truth_used':False,'completed_unix':time.time()},indent=2))
        if variant=='full':
            dst=root/'no_fusion'/sid;dst.mkdir(parents=True,exist_ok=True)
            # Physical copies retain the full common chain and identical refined slots.
            for name in ['inputs','prior_generation','registration','diagnostics','refinement']:
                shutil.copytree(case/name,dst/name,dirs_exist_ok=True)
            shutil.copy2(prior,dst/'final_100k.ply')
            (dst/'completion.json').write_text(json.dumps({'variant':'no_fusion','sample':sid,'final':str((dst/'final_100k.ply').relative_to(root)),'derived_from':'full/'+sid,'sha256':hashlib.sha256(prior.read_bytes()).hexdigest(),'ground_truth_used':False},indent=2))
        return f'{variant}/{sid}: complete'
    jobs=[(v,s) for v in a.variants for s in p['samples']];failures=[]
    with ThreadPoolExecutor(max_workers=a.workers) as pool:
        futures={pool.submit(task,v,s):(v,s) for v,s in jobs}
        for future in as_completed(futures):
            v,s=futures[future]
            try:print(future.result(),flush=True)
            except Exception as e:
                failures.append({'variant':v,'sample':s,'error':str(e)});print('FAILED',v,s,e,flush=True)
            (root/('scheduler_status_'+'_'.join(a.variants)+'.json')).write_text(json.dumps({'failures':failures,'jobs':len(jobs),'completed':sum(f.done() for f in futures)},indent=2))
    if failures:sys.exit(1)
if __name__=='__main__':main()
