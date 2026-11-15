"""Render the prepared KITTI/Waymo cases on disjoint GPUs and merge receipts."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
BLENDER = ROOT / "comparison/tools/blender/blender-4.5.3-linux-x64/blender"
METHODS = ["input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "CompAgent_texture"]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gpus", nargs="+", type=int, default=[1, 2, 4, 5, 6, 7])
    args = parser.parse_args()
    if len(args.gpus) < 2:
        raise ValueError("Use at least two GPUs: one for KITTI and one for Waymo")
    jobs = []
    for dataset, gpus in (("kitti", args.gpus[:1]), ("waymo", args.gpus[1:])):
        folder = BASE / dataset
        configs = json.loads((folder / "camera_settings.json").read_text())
        cases = list(configs)
        for index, gpu in enumerate(gpus):
            selected = cases[index::len(gpus)]
            if not selected:
                continue
            config_name = f"camera_shard_{gpu}.json"
            output_name = f"renders_shard_{gpu}"
            (folder / config_name).write_text(json.dumps({sid: configs[sid] for sid in selected}, indent=2))
            env = os.environ.copy()
            env["CUDA_VISIBLE_DEVICES"] = str(gpu)
            env["LD_LIBRARY_PATH"] = str(ROOT / "comparison/tools/blender/lib") + (":" + env["LD_LIBRARY_PATH"] if env.get("LD_LIBRARY_PATH") else "")
            command = [str(BLENDER), "-b", "-t", "4", "--python-exit-code", "1", "--python", str(folder / "render.py"),
                       "--", "--config", config_name, "--output", output_name, "--res", "1400", "--samples", "128", "--methods", *METHODS]
            logfile = (folder / f"render_gpu{gpu}.log").open("w")
            process = subprocess.Popen(command, cwd=ROOT, env=env, stdout=logfile, stderr=subprocess.STDOUT)
            jobs.append((dataset, gpu, selected, output_name, process, logfile))
            print("START", dataset, gpu, len(selected), process.pid, flush=True)
    failures = []
    for dataset, gpu, selected, output_name, process, logfile in jobs:
        code = process.wait()
        logfile.close()
        print("DONE", dataset, gpu, code, flush=True)
        if code:
            failures.append((dataset, gpu, code))
    if failures:
        raise RuntimeError(f"Blender workers failed: {failures}; see render_gpu*.log")

    for dataset in ("kitti", "waymo"):
        folder = BASE / dataset
        merged = {}
        output = folder / "renders"
        output.mkdir(exist_ok=True)
        for name in sorted(p.name for p in folder.glob("renders_shard_*") if p.is_dir()):
            source = folder / name
            merged.update(json.loads((source / "render_manifest.json").read_text()))
            for case_folder in source.iterdir():
                if not case_folder.is_dir():
                    continue
                destination = output / case_folder.name
                if destination.exists():
                    shutil.rmtree(destination)
                shutil.move(str(case_folder), str(destination))
            shutil.rmtree(source)
        configs = json.loads((folder / "camera_settings.json").read_text())
        if set(merged) != set(configs):
            raise ValueError(f"{dataset}: rendered {len(merged)} of {len(configs)} cases")
        (output / "render_manifest.json").write_text(json.dumps({sid: merged[sid] for sid in configs}, indent=2))
        print("MERGED", dataset, len(merged), flush=True)


if __name__ == "__main__":
    main()
