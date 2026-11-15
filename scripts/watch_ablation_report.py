#!/usr/bin/env python3
"""Update offline tables only when frozen completion receipts change."""
import argparse,json,os,subprocess,sys,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--gpu',default='7');a=ap.parse_args();root=a.root.resolve()
p=json.loads((root/'protocol.json').read_text());expected=[root/v/s/'completion.json' for v in p['variants'] for s in p['samples']]
env=os.environ.copy();env.update(CUDA_VISIBLE_DEVICES=a.gpu,OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2');previous=None
while True:
    present=tuple((str(x),x.stat().st_mtime_ns) for x in expected if x.is_file())
    (root/'progress.json').write_text(json.dumps({'completed':len(present),'total':len(expected),'missing':[str(x.parent.relative_to(root)) for x in expected if not x.is_file()],'updated_unix':time.time()},indent=2))
    if present!=previous:
        with (root/'offline_report.log').open('a') as f:
            r=subprocess.run([sys.executable,str(ROOT/'scripts/report_redwood_ablation.py'),'--root',str(root)],cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT)
        if r.returncode:raise RuntimeError('Offline report failed; see offline_report.log')
        previous=present
    if len(present)==len(expected):break
    time.sleep(30)
