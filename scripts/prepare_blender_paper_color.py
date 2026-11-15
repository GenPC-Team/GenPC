"""Prepare color-prior Ours variants with the existing paper bpy cameras."""

from __future__ import annotations

import ctypes
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import open3d as o3d
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
RUNS = ROOT / "workspace/paper_color_prior_20261114"
OUT = BASE / "paper_color_20261114"
DATASETS = ("scannet", "redwood", "sketchfab", "custom_2")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def link(source: Path, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.symlink_to(source.resolve())
    elif target.resolve() != source.resolve():
        raise ValueError(f"Link changed: {target}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--allow-incomplete", action="store_true")
    parser.add_argument("--datasets", nargs="+", choices=DATASETS, default=DATASETS)
    args = parser.parse_args()
    queue = json.loads((RUNS / "queue.json").read_text())
    fps = ctypes.CDLL(str(BASE / "fps.so"))
    fps.fps.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    for dataset in args.datasets:
        base = BASE / dataset
        local = OUT / dataset
        settings = json.loads((base / "camera_settings.json").read_text())
        baseline_render = json.loads((base / "renders/render_manifest.json").read_text())
        cases = [row for row in queue if row["dataset"] == dataset]
        configs, audit = {}, {}
        for row in cases:
            case, run = row["case"], Path(row["run"])
            state_file = run / "four_stage_pipeline.json"
            if not state_file.is_file():
                if args.allow_incomplete:
                    continue
                raise FileNotFoundError(state_file)
            state = json.loads(state_file.read_text())
            if state["stages"].get("fusion", {}).get("status") != "complete":
                if args.allow_incomplete:
                    continue
                raise ValueError(f"Incomplete pipeline: {dataset}/{case}")
            cloud_path = run / "fusion" / case / "observation_anchored_fused_100k_pixal_texture.ply"
            cloud = o3d.io.read_point_cloud(str(cloud_path))
            points = np.asarray(cloud.points, dtype=np.float32)
            colors = np.rint(np.asarray(cloud.colors) * 255).clip(0, 255).astype(np.uint8)
            if len(points) != 100000 or colors.shape != points.shape or not np.isfinite(points).all():
                raise ValueError(f"Invalid 100k textured cloud: {cloud_path}")
            ids = np.empty(16384, np.int32)
            fps.fps(points.ctypes.data, len(points), len(ids), ids.ctypes.data)
            data = local / "data" / case
            data.mkdir(parents=True, exist_ok=True)
            np.save(data / "ours_source_indices.npy", ids)
            np.savez(data / "CompAgent_texture.npz", points=points[ids], colors=colors[ids])
            cfg = dict(settings[case])
            for method in cfg["methods"]:
                if method != "CompAgent_texture":
                    link(base / "data" / case / f"{method}.npz", data / f"{method}.npz")
                    link(base / "renders" / case / f"{method}.png",
                         local / "renders" / case / f"{method}.png")
            if cfg.get("gt_mesh"):
                link(base / cfg["gt_mesh"], local / cfg["gt_mesh"])
            if cfg.get("normal_blend", 0):
                normal_dir = local / "shading_normals" / case
                normal_dir.mkdir(parents=True, exist_ok=True)
                for method in cfg["methods"]:
                    if method != "CompAgent_texture":
                        link(base / "shading_normals" / case / f"{method}.npy", normal_dir / f"{method}.npy")
                selected = points[ids]
                neighbours = cKDTree(selected).query(selected, k=24)[1]
                local_pts = selected[neighbours]
                local_pts -= local_pts.mean(axis=1, keepdims=True)
                covariance = np.einsum("nki,nkj->nij", local_pts, local_pts)
                _, eigenvectors = np.linalg.eigh(covariance)
                np.save(normal_dir / "CompAgent_texture.npy", eigenvectors[:, :, 0].astype(np.float32))
            cfg["fixed_center_render"] = baseline_render[case]["common_center_render"]
            cfg["fixed_ortho_scale"] = baseline_render[case]["ortho_scale"]
            configs[case] = cfg
            audit[case] = {"source": str(cloud_path), "source_sha256": sha256(cloud_path),
                           "source_count": len(points), "display_count": len(ids),
                           "source_indices": str(data / "ours_source_indices.npy"),
                           "baseline_render_manifest": str(base / "renders/render_manifest.json")}
        if not configs and args.allow_incomplete:
            continue
        script = (base / "render.py").read_text()
        old = "span=max(float(mx[0]-mn[0]),float(mx[2]-mn[2]));ortho=span*1.12"
        new = old + "\n center=np.asarray(cfg['fixed_center_render'],dtype=np.float32);ortho=float(cfg['fixed_ortho_scale'])"
        if script.count(old) != 1:
            raise ValueError(f"Cannot fix shared framing in {dataset} renderer")
        local.mkdir(parents=True, exist_ok=True)
        (local / "render.py").write_text(script.replace(old, new))
        (local / "camera_settings.json").write_text(json.dumps(configs, indent=2) + "\n")
        (local / "data_manifest.json").write_text(json.dumps(audit, indent=2) + "\n")
        if (base / "figure_cases.json").exists():
            (local / "figure_cases.json").write_text((base / "figure_cases.json").read_text())
        print("PREPARED", dataset, len(configs), flush=True)


if __name__ == "__main__":
    main()
