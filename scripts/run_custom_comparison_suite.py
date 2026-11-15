"""Requested Custom8 baselines, multi-GPU ComPC, common metrics and plots."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',type=Path,default=Path('comparison/custom'))
    ap.add_argument('--gpus',nargs='+',default=['0','1','2','3','4','5','6','7'])
    args=ap.parse_args()
    root=args.root.resolve();project=Path(__file__).resolve().parents[1]
    manifest=json.loads((root/'manifest.json').read_text())
    state=dict(status='running',started_at=time.time(),phase='pretrained',cases={})
    lock=threading.RLock()
    def save():
        with lock:
            tmp=root/'suite_progress.pending'
            tmp.write_text(json.dumps(state,indent=2)+'\n');tmp.replace(root/'suite_progress.json')
    def call(stage,script,extra,gpu):
        cmd=[sys.executable,'-u',str(project/'scripts'/script),'--root',str(root),*extra]
        env={**os.environ,'CUDA_VISIBLE_DEVICES':str(gpu),'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'}
        with (root/'logs'/(stage+'.log')).open('a') as f:
            f.write('COMMAND: '+json.dumps(cmd)+'\n');f.flush()
            subprocess.run(cmd,cwd=project,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    save()
    for method in [m for m in manifest['methods'] if m in ['PoinTr','SnowflakeNet','AdaPoinTr','SVDFormer']]:
        state['active_method']=method;save()
        call(method,'run_completion_baseline.py',['--method',method],args.gpus[1] if len(args.gpus)>1 else args.gpus[0])
    state.update(phase='ComPC',active_method=None);save()
    def worker(gpu,cases):
        for case in cases:
            sid=case['id'];d=root/sid/'ComPC';receipt=d/'receipt.json'
            if receipt.exists() and (d/'completion.ply').exists():
                old=json.loads(receipt.read_text())
                assert old['partial_sha256']==case['partial_sha256']
                assert old['output_sha256']==hashlib.sha256((d/'completion.ply').read_bytes()).hexdigest()
                with lock:
                    state['cases'][sid]=dict(status='complete',resumed=True,gpu=gpu);save()
                continue
            with lock:
                state['cases'][sid]=dict(status='running',gpu=gpu,started_at=time.time());save()
            try:
                call('ComPC_'+sid,'run_compc_baseline.py',['--sample',sid],gpu)
                assert receipt.exists()
                with lock:
                    state['cases'][sid].update(status='complete',finished_at=time.time());save()
            except Exception as exc:
                with lock:
                    state['cases'][sid].update(status='failed',error=str(exc));save()
                raise
    failures=[]
    with ThreadPoolExecutor(max_workers=len(args.gpus)) as pool:
        futures=[pool.submit(worker,gpu,manifest['cases'][i::len(args.gpus)]) for i,gpu in enumerate(args.gpus)]
        for f in as_completed(futures):
            try:f.result()
            except Exception as exc:failures.append(str(exc))
    state.update(phase='evaluation',failures=failures);save()
    call('evaluation','evaluate_completion_comparison.py',['--count','16384'],args.gpus[0])
    state.update(phase='visualization');save()
    call('visualization','visualize_completion_comparison.py',[],args.gpus[0])
    verified=0
    for case in manifest['cases']:
        d=root/case['id']
        for method in ['ours']+manifest['methods']:
            p=d/method/'completion.ply';metric=d/method/'metrics.json'
            if not p.exists() or not metric.exists():continue
            v=json.loads(metric.read_text())
            assert v['prediction_sha256']==hashlib.sha256(p.read_bytes()).hexdigest()
            assert v['gt_sha256']==hashlib.sha256(Path(case['gt_offline_only']).read_bytes()).hexdigest()
            assert (d/method/'completion_red_partial_blue.ply').exists()
            verified+=1
        assert (d/'comparison.png').exists()
    state.update(status='complete' if verified==len(manifest['cases'])*(1+len(manifest['methods'])) and not failures else 'incomplete',
                 phase='finished',verified_outputs=verified,finished_at=time.time());save()
    if state['status']!='complete':raise RuntimeError(json.dumps(state))


if __name__=='__main__':
    main()
