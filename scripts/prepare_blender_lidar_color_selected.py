"""Prepare the selected color-prior Ours clouds for the existing bpy paper view."""

from __future__ import annotations

import ctypes
import hashlib
import json
from pathlib import Path

import numpy as np
import open3d as o3d


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
OUT = BASE / "lidar_color_selected"
RUNS = ROOT / "workspace/lidar_color_prior_20261112"
METHODS = ("input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> None:
    selected = json.loads((RUNS / "selection.json").read_text())
    fps = ctypes.CDLL(str(BASE / "fps.so"))
    fps.fps.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    grouped: dict[str, dict] = {"waymo": {}, "kitti": {}}
    sources: dict[str, dict] = {"waymo": {}, "kitti": {}}
    for row in selected:
        dataset, case = row["dataset"], row["case"]
        run = Path(row["run"])
        state = json.loads((run / "four_stage_pipeline.json").read_text())
        if state["stages"].get("fusion", {}).get("status") != "complete":
            raise ValueError(f"Incomplete color pipeline: {dataset}/{case}")
        cloud_path = run / "fusion" / case / "observation_anchored_fused_100k_pixal_texture.ply"
        if not cloud_path.is_file():
            raise FileNotFoundError(cloud_path)
        cloud = o3d.io.read_point_cloud(str(cloud_path))
        points = np.asarray(cloud.points).astype(np.float32)
        colors = np.rint(np.asarray(cloud.colors) * 255).clip(0, 255).astype(np.uint8)
        if len(points) != 100_000 or len(colors) != len(points) or not np.isfinite(points).all():
            raise ValueError(f"Invalid colored Ours cloud: {cloud_path}")
        indices = np.empty(16_384, np.int32)
        fps.fps(points.ctypes.data, len(points), len(indices), indices.ctypes.data)

        base = BASE / dataset
        local = OUT / dataset
        data = local / "data" / case
        data.mkdir(parents=True, exist_ok=True)
        for method in METHODS:
            source = (base / "data" / case / f"{method}.npz").resolve()
            link = data / f"{method}.npz"
            if not link.exists():
                link.symlink_to(source)
            elif link.resolve() != source:
                raise ValueError(f"Baseline method link changed: {link}")
        np.save(data / "ours_source_indices.npy", indices)
        np.savez(data / "CompAgent_texture.npz", points=points[indices], colors=colors[indices])

        original_cfg = json.loads((base / "camera_settings.json").read_text())[case]
        original_render = json.loads((base / "renders/render_manifest.json").read_text())[case]
        cfg = dict(original_cfg)
        cfg["fixed_center_render"] = original_render["common_center_render"]
        cfg["fixed_ortho_scale"] = original_render["ortho_scale"]
        grouped[dataset][case] = cfg
        sources[dataset][case] = {
            "new_color_source": str(cloud_path), "new_color_sha256": sha256(cloud_path),
            "new_color_count": len(points), "display_count": len(indices),
            "baseline_data": {method: str((base / "data" / case / f"{method}.npz").resolve())
                              for method in METHODS},
            "baseline_camera_manifest": str(base / "renders/render_manifest.json"),
        }
    for dataset, cases in grouped.items():
        local = OUT / dataset
        script = (BASE / dataset / "render.py").read_text()
        old = "span=max(float(mx[0]-mn[0]),float(mx[2]-mn[2]));ortho=span*1.12"
        new = (old + "\n center=np.asarray(cfg['fixed_center_render'],dtype=np.float32);"
               "ortho=float(cfg['fixed_ortho_scale'])")
        if script.count(old) != 1:
            raise ValueError("Cannot fix common paper framing in Blender script")
        (local / "render.py").write_text(script.replace(old, new))
        (local / "camera_settings.json").write_text(json.dumps(cases, indent=2) + "\n")
        (local / "data_manifest.json").write_text(json.dumps(sources[dataset], indent=2) + "\n")
        print("PREPARED", dataset, len(cases), flush=True)


if __name__ == "__main__":
    main()
