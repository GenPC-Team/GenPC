"""Import and evaluate newly completed mainline outputs for a comparison suite."""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--root',type=Path,default=Path('comparison'))
    ap.add_argument('--gpu',default='0')
    ap.add_argument('--poll-seconds',type=int,default=60)
    ap.add_argument('--timeout-hours',type=float,default=48)
    args=ap.parse_args();root=args.root.resolve()
    project=Path(__file__).resolve().parents[1]
    env=os.environ.copy();env['CUDA_VISIBLE_DEVICES']=args.gpu
    deadline=time.time()+args.timeout_hours*3600
    while time.time()<deadline:
        cases=json.loads((root/'manifest.json').read_text())['cases']
        ready=[];pending=[]
        for case in cases:
            out=root/'scannet'/case['id']/'ours'
            source=Path(case['ours_source'])
            if not (out/'metrics.json').exists():
                pending.append(case['id'])
                if source.is_file() and (source.parent.parent/'completion.json').is_file():
                    ready.append(case['id'])
        (root/'mainline_sync_progress.json').write_text(json.dumps({
            'expected':len(cases),'pending':pending,'ready':ready,
            'status':'complete' if not pending else 'watching',
            'updated_at':time.time()},indent=2)+'\n')
        if not pending:
            return
        if ready:
            with (root/'logs/mainline_sync_evaluation.log').open('a') as log:
                subprocess.run([sys.executable,str(project/'scripts/evaluate_completion_comparison.py'),
                                '--root',str(root)],env=env,cwd=project,stdout=log,stderr=subprocess.STDOUT,check=True)
            for sid in ready:
                with (root/'logs/mainline_sync_visualization.log').open('a') as log:
                    subprocess.run([sys.executable,str(project/'scripts/visualize_completion_comparison.py'),
                                    '--root',str(root),'--sample',sid],env=env,cwd=project,stdout=log,stderr=subprocess.STDOUT,check=True)
            print('Imported completed mainline outputs:',ready,flush=True)
            continue
        time.sleep(args.poll_seconds)
    raise TimeoutError('Mainline completion watcher timed out; pending IDs are in mainline_sync_progress.json')


if __name__=='__main__':
    main()
