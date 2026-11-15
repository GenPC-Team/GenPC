"""Prepare all 40 recolored Aircraft Ours clouds for bpy/Cycles rendering."""

from __future__ import annotations

import ctypes
import hashlib
import json
import shutil
from pathlib import Path

import numpy as np
import open3d as o3d

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
RUNS = ROOT / "workspace/paper_color_prior_20261114"
OUT = BASE / "aircraft"


def main() -> None:
    queue = [row for row in json.loads((RUNS / "queue.json").read_text())
             if row["dataset"] == "aircraft"]
    fps = ctypes.CDLL(str(BASE / "fps.so"))
    fps.fps.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    configs, sources = {}, {}
    for row in queue:
        case, run = row["case"], Path(row["run"])
        state = json.loads((run / "four_stage_pipeline.json").read_text())
        if state["stages"].get("fusion", {}).get("status") != "complete":
            raise ValueError(f"Incomplete Aircraft color pipeline: {case}")
        source = run / "fusion" / case / "observation_anchored_fused_100k_pixal_texture.ply"
        cloud = o3d.io.read_point_cloud(str(source))
        points = np.asarray(cloud.points, dtype=np.float32)
        colors = np.rint(np.asarray(cloud.colors) * 255).clip(0, 255).astype(np.uint8)
        if points.shape != (100000, 3) or colors.shape != points.shape or not np.isfinite(points).all():
            raise ValueError(f"Invalid Aircraft textured PLY: {source}")
        ids = np.empty(16384, np.int32)
        fps.fps(points.ctypes.data, len(points), len(ids), ids.ctypes.data)
        data = OUT / "data" / case
        data.mkdir(parents=True, exist_ok=True)
        np.save(data / "ours_source_indices.npy", ids)
        np.savez(data / "CompAgent_texture.npz", points=points[ids], colors=colors[ids])
        camera_file = ROOT / "data/aircraft/metadata" / f"{case}.json"
        camera = json.loads(camera_file.read_text())
        eye = np.asarray(camera["eye"], dtype=float) - np.asarray(camera["target"], dtype=float)
        up = np.asarray(camera["world_up"], dtype=float)
        eye /= np.linalg.norm(eye)
        right = np.cross(up, eye)
        right /= np.linalg.norm(right)
        upright = np.cross(eye, right)
        extent = np.ptp(points @ np.stack((right, upright), axis=1), axis=0)
        radius = float(max(extent) * 0.0027)
        configs[case] = {"eye_raw": eye.tolist(), "up_raw": up.tolist(),
                         "radius": radius, "methods": ["CompAgent_texture"],
                         "azimuth": camera["azimuth_degrees"],
                         "elevation": camera["elevation_degrees"],
                         "camera_source": str(camera_file)}
        sources[case] = {"source": str(source),
                         "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
                         "source_count": len(points), "display_count": len(ids),
                         "source_indices": str(data / "ours_source_indices.npy")}
    OUT.mkdir(parents=True, exist_ok=True)
    shutil.copy2(BASE / "custom_2/render.py", OUT / "render.py")
    (OUT / "camera_settings.json").write_text(json.dumps(configs, ensure_ascii=False, indent=2) + "\n")
    (OUT / "data_manifest.json").write_text(json.dumps(sources, ensure_ascii=False, indent=2) + "\n")
    print("PREPARED aircraft", len(configs), flush=True)


if __name__ == "__main__":
    main()
