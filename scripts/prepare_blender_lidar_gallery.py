"""Prepare the completed KITTI20 and Waymo76 comparison cases for Blender.

No inference or registration is run here. Every method keeps its source points;
only the existing paper renderer's deterministic 16,384-point FPS is applied
to the 100k textured Ours cloud. Camera orientation uses the partial scan and
the dataset's physical up axis, never a baseline prediction.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import numpy as np
import open3d as o3d


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "comparison/blender_rendering"
METHODS = ["input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "CompAgent_texture"]
FPS_COUNT = 16384


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def camera(partial: np.ndarray, complete: np.ndarray, dataset: str, category: str) -> tuple[list[float], list[float]]:
    up = np.array([0.0, -1.0 if dataset == "kitti" else 1.0, 0.0])
    observed_offset = partial.mean(axis=0) - complete.mean(axis=0)
    observed_offset[1] = 0
    if category == "pedestrian" and np.linalg.norm(observed_offset) > 0.04:
        side = observed_offset / np.linalg.norm(observed_offset)
    else:
        horizontal = partial[:, (0, 2)]
        eigval, eigvec = np.linalg.eigh(np.cov(horizontal.T))
        major = eigvec[:, np.argmax(eigval)]
        side = np.array([-major[1], 0.0, major[0]])
        if np.dot(side, observed_offset) < -0.02 or (abs(np.dot(side, observed_offset)) <= 0.02 and side[2] < 0):
            side = -side
    eye = side + 0.18 * up
    eye /= np.linalg.norm(eye)
    return eye.tolist(), up.tolist()


def prepare_case(dataset: str, case: dict, fps: ctypes.CDLL) -> tuple[str, dict, dict]:
    sid = case["id"]
    folder = OUT / dataset / "data" / sid
    folder.mkdir(parents=True, exist_ok=True)
    sources = {"input": Path(case["partial"])}
    for method in METHODS[1:-1]:
        sources[method] = ROOT / "comparison" / dataset / sid / method / "completion.ply"
    sources["CompAgent_texture"] = ROOT / "workspace/sparse_observation_final" / dataset / sid / "fusion/observation_anchored_fused_100k_pixal_texture.ply"

    arrays = {}
    audit = {}
    for method, source in sources.items():
        if not source.is_file():
            raise FileNotFoundError(source)
        cloud = o3d.io.read_point_cloud(str(source))
        source_points = np.asarray(cloud.points)
        points = source_points.astype(np.float32)
        if len(points) == 0 or not np.isfinite(points).all():
            raise ValueError(f"Invalid source point cloud: {source}")
        has_rgb = cloud.has_colors()
        colors = (np.asarray(cloud.colors) * 255).round().clip(0, 255).astype(np.uint8) if has_rgb else np.full((len(points), 3), 255, np.uint8)
        if method == "CompAgent_texture":
            reference = o3d.io.read_point_cloud(str(ROOT / "comparison" / dataset / sid / "ours/completion.ply"))
            if len(reference.points) != len(points) or not np.array_equal(np.asarray(reference.points), source_points):
                raise ValueError(f"Textured Ours geometry does not match comparison result: {sid}")
            if len(points) > FPS_COUNT:
                indices = np.empty(FPS_COUNT, np.int32)
                fps.fps(points.ctypes.data, len(points), len(indices), indices.ctypes.data)
                np.save(folder / "ours_source_indices.npy", indices)
                points, colors = points[indices], colors[indices]
        np.savez(folder / f"{method}.npz", points=points, colors=colors)
        arrays[method] = points
        audit[method] = {"source": str(source.resolve()), "sha256": sha256(source),
                         "source_count": len(cloud.points), "rendered_count": len(points),
                         "original_rgb": bool(has_rgb)}

    partial, complete = arrays["input"], arrays["CompAgent_texture"]
    eye, up = camera(partial, complete, dataset, case["category"])
    span = float(np.ptp(partial, axis=0).max())
    config = {"eye_raw": eye, "up_raw": up, "radius": span * 0.0028,
              "methods": METHODS, "category": case["category"],
              "camera_policy": "partial horizontal PCA side (pedestrian: observed-side offset when informative), 10.2 degree elevation",
              "source_case": sid}
    return sid, config, audit


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("datasets", nargs="*")
    parser.add_argument("--workers", type=int, default=4)
    args = parser.parse_args()
    if any(name not in {"kitti", "waymo"} for name in args.datasets):
        parser.error("datasets must be kitti or waymo")
    fps = ctypes.CDLL(str(OUT / "fps.so"))
    fps.fps.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    renderer = (OUT / "redwood/render.py").read_text()
    for dataset in args.datasets or ["kitti", "waymo"]:
        root = OUT / dataset
        root.mkdir(exist_ok=True)
        (root / "render.py").write_text(renderer)
        cases = json.loads((ROOT / "comparison" / dataset / "manifest.json").read_text())["cases"]
        results = {}
        with ThreadPoolExecutor(max_workers=args.workers) as pool:
            futures = {pool.submit(prepare_case, dataset, case, fps): case["id"] for case in cases}
            for future in as_completed(futures):
                sid, config, audit = future.result()
                results[sid] = (config, audit)
                print("PREPARED", dataset, sid, flush=True)
        ordered = [case["id"] for case in cases]
        (root / "camera_settings.json").write_text(json.dumps({sid: results[sid][0] for sid in ordered}, indent=2))
        (root / "data_manifest.json").write_text(json.dumps({sid: results[sid][1] for sid in ordered}, indent=2))
        print("DATASET_DONE", dataset, len(ordered), flush=True)


if __name__ == "__main__":
    main()
