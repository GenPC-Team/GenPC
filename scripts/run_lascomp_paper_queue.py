"""Wait for frozen official weights, then reproduce the paper's selected cases."""
import os,json,time,subprocess,sys,threading,hashlib,shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'comparison/lascomp_paper'
OUT.mkdir(exist_ok=True)
state={'status':'waiting_weights','cases':{}}
lock=threading.RLock()
def save():
 with lock:
  tmp=OUT/'progress.pending';tmp.write_text(json.dumps(state,indent=2));tmp.replace(OUT/'progress.json')
save()
while not (ROOT/'comparison/checkpoints/lascomp/download_complete.json').exists():time.sleep(20)
state['status']='waiting_redwood_gpus';save()
while True:
 p=ROOT/'comparison/redwood/suite_progress.json'
 if p.exists() and json.loads(p.read_text()).get('phase') in ['evaluation','visualization','finished']:break
 time.sleep(20)
jobs=[(ROOT/'comparison/redwood',c['id']) for c in json.loads((ROOT/'comparison/redwood/manifest.json').read_text())['cases']]
jobs += [(ROOT/'comparison',c['sample']) for c in json.loads((ROOT/'comparison/scannet_paper_easy3d/manifest.json').read_text())['sources']]
state.update(status='running',samples=[s for _,s in jobs]);save()
def worker(gpu,items):
 for root,sid in items:
  d=root/('scannet' if root==ROOT/'comparison' else '')/sid/'LaS-Comp'
  if (d/'receipt.json').exists() and (d/'completion.ply').exists():
   receipt=json.loads((d/'receipt.json').read_text())
   params=receipt.get('effective_sampler_parameters',{})
   if receipt.get('status')=='complete' and params.get('cfg_strength')==0.0 and params.get('rescale_t')==4.0 and receipt['output_sha256']==hashlib.sha256((d/'completion.ply').read_bytes()).hexdigest():
    with lock:state['cases'][sid]={'status':'complete','resumed':True};save()
    continue
  if d.exists():
   backup=d.with_name('LaS-Comp_previous_'+str(time.time_ns()))
   shutil.move(str(d),str(backup))
  with lock:state['cases'][sid]={'status':'running','gpu':gpu};save()
  cmd=[sys.executable,'-u',str(ROOT/'scripts/run_lascomp_baseline.py'),'--root',str(root),'--sample',sid]
  env={**os.environ,'CUDA_VISIBLE_DEVICES':str(gpu),'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1'}
  with (OUT/(sid+'.log')).open('w') as f:
   r=subprocess.run(cmd,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT)
  with lock:state['cases'][sid].update(status='complete' if r.returncode==0 else 'failed',returncode=r.returncode);save()
with ThreadPoolExecutor(max_workers=2) as pool:
 list(pool.map(lambda t:worker(*t),[(gpu,jobs[i::2]) for i,gpu in enumerate([2,5])]))
state['status']='inference_complete' if all(c['status']=='complete' for c in state['cases'].values()) else 'needs_attention'
save()

if state['status']=='inference_complete':
 state['status']='evaluation_and_figures';save()
 with (OUT/'finalization.log').open('w') as f:
  ret=subprocess.run([sys.executable,str(ROOT/'scripts/finalize_lascomp_paper.py')],cwd=ROOT,stdout=f,stderr=subprocess.STDOUT)
 state['status']='complete' if ret.returncode==0 else 'finalization_failed';save()
