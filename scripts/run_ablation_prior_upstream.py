#!/usr/bin/env python3
"""Single-pass no-agent prior ablation: deterministic preprocessing and fixed registration.
No semantic approval is fabricated. This bypasses the accepted-prior pipeline
entrypoint deliberately and records that review is absent.
"""
import argparse,hashlib,json,os,shutil,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from PIL import Image
from scripts.install_depth_conditioned_semantic import match_full_canvas
from src.moge_pixel_bridge import run_rmbg_mask,save_mask_png


def main():
    ap=argparse.ArgumentParser();ap.add_argument('--root',type=Path,required=True);ap.add_argument('--sample',required=True);a=ap.parse_args()
    root=a.root.resolve();sid=a.sample;case=root/'no_prior_upstream'/sid;shared=root/'shared'/sid
    source=case/'prior_generation/semantic.png';prompt=case/'prior_generation/prompt.txt'
    if not source.is_file() or not prompt.is_file():raise FileNotFoundError('Save exactly one Image Gen candidate and its prompt first')
    camera=case/'inputs/camera'/sid;camera.mkdir(parents=True,exist_ok=True)
    for name in ['depth.png','camera.pth','point_uv.npy','mask.png']:
        src=shared/'inputs/camera'/sid/name
        if src.is_file():shutil.copy2(src,camera/name)
    partial=case/'inputs/partial'/f'{sid}.ply';partial.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(shared/'inputs/partial'/f'{sid}.ply',partial)
    image,depth,mapping=match_full_canvas(Image.open(source),Image.open(camera/'depth.png'),512)
    image.save(camera/'img.png');depth.save(camera/'comparison_depth.png')
    alpha=run_rmbg_mask(camera/'img.png',camera/'img_rmbg.png',ROOT/'models/RMBG-2.0')
    save_mask_png(camera/f'{sid}_moge_to_raw_partial_object_mask.png',alpha)
    # Release the process-local RMBG cache before launching memory-heavy Pixal.
    import tools.RMBG as rmbg_cache
    import gc,torch
    rmbg_cache._model=None;gc.collect();torch.cuda.empty_cache()
    pixal=case/'inputs/pixal'/sid;pixal.mkdir(parents=True,exist_ok=True)
    shutil.copy2(camera/'img_rmbg.png',pixal/'gpt_image.png')
    with Image.open(pixal/'gpt_image.png') as im:
        if im.mode!='RGBA' or im.getchannel('A').getextrema()[0]!=0:raise ValueError('transparent Pixal input required')
    record={'sample':sid,'variant':'no_prior_agent','semantic_review_performed':False,'interpretation_performed':False,'candidates':1,'selection':'first candidate, no quality selection','prompt':prompt.read_text(),'negative_prompt':None,'model':'Codex built-in Image Gen','provider_checkpoint':'UNKNOWN','seed':'UNKNOWN','steps':'UNKNOWN','guidance':'UNKNOWN','canvas_mapping':mapping,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'ground_truth_used':False}
    (case/'prior_generation/generation.json').write_text(json.dumps(record,indent=2))
    env=os.environ.copy();env.update(PIXAL3D_SOURCE=str(ROOT/'models/Pixal3D'),PYOPENGL_PLATFORM='egl',ATTN_BACKEND='sdpa',SPARSE_ATTN_BACKEND='sdpa')
    def run(name,args):
        logs=case/'logs';logs.mkdir(exist_ok=True);cmd=[sys.executable,*map(str,args)];(logs/f'{name}.command.json').write_text(json.dumps(cmd,indent=2))
        with (logs/f'{name}.log').open('a') as f:subprocess.run(cmd,cwd=ROOT,env=env,stdout=f,stderr=subprocess.STDOUT,check=True)
    run('pixal',[ROOT/'scripts/run_pixal3d_gpt_batch.py','--input-root',case/'inputs/pixal','--output-root',case/'inputs/pixal','--ids',sid,'--model',ROOT/'models/Pixal3D-weights','--dino',ROOT/'models/dinov3-vitl16-pretrain-lvd1689m','--moge',ROOT/'models/moge-2-vitl','--rmbg',ROOT/'models/RMBG-2.0','--decimation-target','120000','--texture-size','1024'])
    run('registration',[ROOT/'scripts/run_fixed_pixal_moge_registration.py','--samples',sid,'--pixal-root',case/'inputs/pixal','--camera-root',case/'inputs/camera','--partial-root',case/'inputs/partial','--output-root',case/'registration_raw','--moge-model',ROOT/'models/moge-2-vitl/model.pt','--rmbg-model',ROOT/'models/RMBG-2.0'])
    shutil.copytree(case/'registration_raw'/sid,case/'registration',dirs_exist_ok=True)
    run('diagnostics',[ROOT/'scripts/run_multiview_diagnostics.py','--registered-prior',case/'registration/final/camera1_amplified_registered_100k.ply','--partial',partial,'--camera',camera/'camera.pth','--output-dir',case/'diagnostics'])
    (case/'upstream_complete.json').write_text(json.dumps(record,indent=2))
if __name__=='__main__':main()
