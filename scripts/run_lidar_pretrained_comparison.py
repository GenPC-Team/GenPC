"""Run the three pretrained baselines, then offline LiDAR metrics and plots."""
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
    args=ap.parse_args()
    project=Path(__file__).resolve().parents[1]
    env={**os.environ,'CUDA_VISIBLE_DEVICES':args.gpu,'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'}
    for dataset in ['kitti','waymo']:
        root=args.root.resolve()/dataset
        state=dict(status='running',dataset=dataset,started_at=time.time(),completed=[])
        jobs=[(m,'run_completion_baseline.py',['--method',m]) for m in ['PoinTr','SnowflakeNet','AdaPoinTr']]
        jobs += [('evaluation','evaluate_lidar_comparison.py',[]),('visualization','visualize_completion_comparison.py',[])]
        for stage,script,extra in jobs:
            state['active_stage']=stage
            (root/'pretrained_progress.json').write_text(json.dumps(state,indent=2)+'\n')
            log=root/'logs'/(stage+'.log')
            cmd=[sys.executable,'-u',str(project/'scripts'/script),'--root',str(root),*extra]
            with log.open('a') as f:
                result=subprocess.run(cmd,cwd=project,env=env,stdout=f,stderr=subprocess.STDOUT)
            if result.returncode:
                state.update(status='failed',returncode=result.returncode,log=str(log))
                (root/'pretrained_progress.json').write_text(json.dumps(state,indent=2)+'\n')
                raise RuntimeError(f'{dataset}/{stage} failed; see {log}')
            state['completed'].append(stage)
        state.update(status='complete',active_stage=None,finished_at=time.time())
        (root/'pretrained_progress.json').write_text(json.dumps(state,indent=2)+'\n')


if __name__=='__main__':
    main()
