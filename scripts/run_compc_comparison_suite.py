"""Sequential ComPC suite with receipts, per-case logs, and offline evaluation."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
import psutil
from comparison_common import assets_folder, case_folder


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',type=Path,default=Path('comparison'))
    ap.add_argument('--gpu',default='0')
    ap.add_argument('--wait-for-weights',action='store_true')
    ap.add_argument('--wait-for-pid',type=int,help='Let an already-running case finish before resuming the queue')
    args=ap.parse_args()
    root=args.root.resolve()
    project=Path(__file__).resolve().parents[1]
    if args.wait_for_pid:
        try:
            running=psutil.Process(args.wait_for_pid)
            (root/'compc_progress.json').write_text(json.dumps({'method':'ComPC',
                'status':'waiting_for_existing_case','case_pid':args.wait_for_pid},indent=2)+'\n')
            while running.is_running() and running.status()!=psutil.STATUS_ZOMBIE:
                time.sleep(2)
        except psutil.NoSuchProcess:
            pass
    manifest=json.loads((root/'manifest.json').read_text())
    assets=assets_folder(root, manifest)
    weight_info=json.loads((assets/'sources.json').read_text())['ComPC']['weights']
    deadline=time.time()+3600
    for relative,expected_hash in weight_info['sha256'].items():
        weight=assets/'checkpoints/zero123-xl-diffusers'/relative
        while not weight.is_file() and args.wait_for_weights and time.time()<deadline:
            (root/'compc_progress.json').write_text(json.dumps({'status':'waiting_for_weights',
                'file':str(weight),'updated_at':time.time()},indent=2)+'\n')
            time.sleep(15)
        if not weight.is_file():raise FileNotFoundError(weight)
        if hashlib.sha256(weight.read_bytes()).hexdigest()!=expected_hash:
            raise ValueError('Checkpoint hash mismatch: '+str(weight))
    env=os.environ.copy();env['CUDA_VISIBLE_DEVICES']=args.gpu
    state={'method':'ComPC','status':'running','cases':[], 'started_at':time.time()}
    handled=set()
    while True:
        manifest=json.loads((root/'manifest.json').read_text())
        rows=manifest['cases']
        pending=sorted([r for r in rows if r['id'] not in handled],key=lambda c:c['id'])
        if not pending:
            break
        row=pending[0]
        sid=row['id'];folder=case_folder(root, manifest, sid)/'ComPC'
        handled.add(sid)
        # Respect exclusions made while another case is still optimizing.
        active_ids={c['id'] for c in json.loads((root/'manifest.json').read_text())['cases']}
        if sid not in active_ids:
            print('Excluded from current manifest:',sid,flush=True)
            continue
        receipt=folder/'receipt.json'
        if receipt.exists() and (folder/'completion.ply').exists():
            old=json.loads(receipt.read_text())
            if old['partial_sha256']!=hashlib.sha256(Path(row['partial']).read_bytes()).hexdigest():
                raise ValueError('Stale input receipt '+sid)
            if old.get('input_transform') != row.get('input_transform'):
                raise ValueError('Stale input transform '+sid)
            state['cases'].append({'sample':sid,'status':'complete','resumed':True})
            continue
        state['active_sample']=sid
        (root/'compc_progress.json').write_text(json.dumps(state,indent=2)+'\n')
        log=root/'logs'/f'compc_{sid}.log'
        if log.exists():
            log.rename(log.with_name(log.stem+f'.previous_{int(time.time())}.log'))
        with log.open('w') as f:
            result=subprocess.run([sys.executable,'-u',str(project/'scripts/run_compc_baseline.py'),
                                   '--root',str(root),'--sample',sid],cwd=project,env=env,stdout=f,stderr=subprocess.STDOUT)
        ok=result.returncode==0 and receipt.exists()
        state['cases'].append({'sample':sid,'status':'complete' if ok else 'failed','returncode':result.returncode})
        if not ok:
            state['status']='failed';(root/'compc_progress.json').write_text(json.dumps(state,indent=2)+'\n')
            raise RuntimeError(f'ComPC {sid} failed; see {log}')
        with (root/'logs/evaluation_compc.log').open('a') as f:
            evaluator = 'evaluate_lidar_comparison.py' if manifest.get('paired_gt_available') is False else 'evaluate_completion_comparison.py'
            subprocess.run([sys.executable,str(project/'scripts'/evaluator),
                            '--root',str(root)],cwd=project,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        with (root/'logs/visualization_compc.log').open('a') as f:
            subprocess.run([sys.executable,str(project/'scripts/visualize_completion_comparison.py'),
                            '--root',str(root),'--sample',sid],cwd=project,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
        print('Completed',sid,flush=True)
    state.update(status='complete',finished_at=time.time(),active_sample=None)
    (root/'compc_progress.json').write_text(json.dumps(state,indent=2)+'\n')


if __name__=='__main__':
    main()
