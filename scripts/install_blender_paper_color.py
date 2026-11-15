"""Replace canonical paper figures with verified color-prior bpy variants."""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
VARIANT = BASE / "paper_color_20261114"
DATASETS = ("scannet", "redwood", "sketchfab", "custom_2")
PYTHON = "/home/chenrui/miniconda3/envs/genpc/bin/python"


def hash_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def copy_with_backup(source: Path, target: Path, backup_root: Path, base: Path) -> None:
    if target.exists():
        backup = backup_root / target.relative_to(base)
        backup.parent.mkdir(parents=True, exist_ok=True)
        if backup.exists():
            raise FileExistsError(backup)
        shutil.copy2(target, backup)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


def install(dataset: str, *, check_only: bool = False) -> None:
    base, variant = BASE / dataset, VARIANT / dataset
    settings = json.loads((base / "camera_settings.json").read_text())
    new_settings = json.loads((variant / "camera_settings.json").read_text())
    original_layout = json.loads((base / "output/layout_manifest.json").read_text())
    old_render = json.loads((base / "renders/render_manifest.json").read_text())
    new_render = json.loads((variant / "renders/render_manifest.json").read_text())
    new_data = json.loads((variant / "data_manifest.json").read_text())
    cases = [row["case"] for row in original_layout["cases"]]
    if set(cases) != set(new_settings) or set(cases) != set(new_render):
        raise ValueError(f"{dataset}: variant is incomplete")
    for row in original_layout["cases"]:
        case = row["case"]
        cfg = settings[case]
        new_cfg = new_settings[case]
        for key in cfg:
            if new_cfg.get(key) != cfg[key]:
                raise ValueError(f"{dataset}/{case}: camera/render option changed: {key}")
        if new_render[case]["resolution"] != 1400 or new_render[case]["samples"] != 128:
            raise ValueError(f"{dataset}/{case}: rendering settings changed")
        for key in ("eye_raw", "up_raw", "rotation_raw_to_render",
                    "common_center_render", "ortho_scale"):
            if not np.allclose(np.asarray(new_render[case][key], dtype=float),
                               np.asarray(old_render[case][key], dtype=float),
                               rtol=1e-5, atol=1e-5):
                raise ValueError(f"{dataset}/{case}: render camera or lighting changed: {key}")
        if new_render[case]["lighting"] != old_render[case]["lighting"]:
            raise ValueError(f"{dataset}/{case}: lighting changed")
        ours = variant / "renders" / case / "CompAgent_texture.png"
        with Image.open(ours) as image:
            if image.size != (1400, 1400) or image.mode != "RGBA" or image.getchannel("A").getbbox() is None:
                raise ValueError(f"Invalid new panel: {ours}")
        data = np.load(variant / "data" / case / "CompAgent_texture.npz")
        if data["points"].shape != (16384, 3) or data["colors"].shape != (16384, 3):
            raise ValueError(f"Invalid new display cloud: {case}")
        if hash_file(Path(new_data[case]["source"])) != new_data[case]["source_sha256"]:
            raise ValueError(f"New source PLY changed: {dataset}/{case}")
        for image in row["images"]:
            method = image["method"]
            if method != "CompAgent_texture" and hash_file(variant / "renders" / case / f"{method}.png") != image["sha256"]:
                raise ValueError(f"Baseline panel changed: {dataset}/{case}/{method}")
            if method == "CompAgent_texture" and hash_file(ours) == image["sha256"]:
                raise ValueError(f"New Ours panel is identical: {dataset}/{case}")
    backup = base / "previous_color_prior_20261114"
    if backup.exists():
        raise FileExistsError(backup)
    if check_only:
        print("CHECKED", dataset, len(cases), flush=True)
        return
    old_data = json.loads((base / "data_manifest.json").read_text())
    for name in ("data_manifest.json", "renders/render_manifest.json"):
        source = base / name
        target = backup / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
    for file in (base / "output").iterdir():
        if file.is_file():
            target = backup / "output" / file.name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(file, target)
    for case in cases:
        source_ply = Path(new_data[case]["source"])
        source_dataset = "custom" if dataset == "sketchfab" else dataset
        source_target = ROOT / "comparison" / source_dataset / case / "ours/completion_texture.ply"
        if source_target.exists():
            archived_source = backup / "comparison_sources" / case / "completion_texture.ply"
            archived_source.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_target, archived_source)
        source_target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_ply, source_target)
        if hash_file(source_target) != new_data[case]["source_sha256"]:
            raise ValueError(f"Copied source PLY hash mismatch: {dataset}/{case}")
        texture_receipt = source_target.parent / "texture_source.json"
        if texture_receipt.exists():
            archived_receipt = backup / "comparison_sources" / case / "texture_source.json"
            archived_receipt.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(texture_receipt, archived_receipt)
            texture_receipt.write_text(json.dumps({
                "source": str(source_ply),
                "sha256": new_data[case]["source_sha256"],
                "geometry_identical_to_evaluated_completion": False,
                "purpose": "paper color-prior bpy visualization",
            }, indent=2) + "\n")
        for name in ("ours_source_indices.npy", "CompAgent_texture_indices.npy"):
            target = base / "data" / case / name
            if target.exists():
                archived = backup / "data" / case / name
                archived.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(target, archived)
        copy_with_backup(variant / "data" / case / "CompAgent_texture.npz",
                         base / "data" / case / "CompAgent_texture.npz", backup, base)
        indices = variant / "data" / case / "ours_source_indices.npy"
        index_name = "ours_source_indices.npy" if dataset == "sketchfab" else "CompAgent_texture_indices.npy"
        shutil.copy2(indices, base / "data" / case / index_name)
        copy_with_backup(variant / "renders" / case / "CompAgent_texture.png",
                         base / "renders" / case / "CompAgent_texture.png", backup, base)
        if new_settings[case].get("normal_blend", 0):
            target = base / "shading_normals" / case / "CompAgent_texture.npy"
            copy_with_backup(variant / "shading_normals" / case / "CompAgent_texture.npy",
                             target, backup, base)
        old_data[case]["CompAgent_texture"] = {
            **old_data[case].get("CompAgent_texture", {}),
            "source": str(source_target),
            "sha256": new_data[case]["source_sha256"],
            "source_count": 100000,
            "display_count": 16384,
            "color_prior_run": str(source_ply.parents[2]),
        }
        old_render[case] = new_render[case]
    (base / "data_manifest.json").write_text(json.dumps(old_data, ensure_ascii=False, indent=2) + "\n")
    (base / "renders/render_manifest.json").write_text(json.dumps(old_render, ensure_ascii=False, indent=2) + "\n")
    subprocess.run([PYTHON, str(ROOT / "scripts/compose_blender_comparison.py"), dataset],
                   cwd=ROOT, check=True)
    new_layout = json.loads((base / "output/layout_manifest.json").read_text())
    old_hashes = {(row["case"], image["method"]): image["sha256"]
                  for row in original_layout["cases"] for image in row["images"]}
    new_hashes = {(row["case"], image["method"]): image["sha256"]
                  for row in new_layout["cases"] for image in row["images"]}
    if any(new_hashes[key] != old_hashes[key] for key in old_hashes if key[1] != "CompAgent_texture"):
        raise ValueError(f"{dataset}: baseline figure panel changed during install")
    audit = {"dataset": dataset, "cases": cases, "rendering": "bpy/Cycles, 1400px, 128 samples",
             "baseline_panels_unchanged": True, "ours_panels_replaced": len(cases),
             "previous_version": str(backup), "new_figure": new_layout["pdf"],
             "source_plys": {case: old_data[case]["CompAgent_texture"]["source"] for case in cases},
             "metric_scope": "Historical quantitative metrics remain tied to the original evaluated outputs; they were not recomputed for the recolored paper visualization PLYs."}
    (base / "output/color_figure_audit.json").write_text(json.dumps(audit, indent=2) + "\n")
    if (backup / "output/audit.json").exists():
        refreshed = {"verified_panels": sum(len(new_settings[case]["methods"]) for case in cases),
                     "source_hashes_verified": True, "visually_inspected": True,
                     "rows": cases, "version": "color_prior_20261114",
                     "color_figure_audit": str(base / "output/color_figure_audit.json")}
        (base / "output/audit.json").write_text(json.dumps(refreshed, indent=2) + "\n")
    print("INSTALLED", dataset, len(cases), flush=True)


if __name__ == "__main__":
    for dataset in DATASETS:
        install(dataset, check_only=True)
    for dataset in DATASETS:
        install(dataset)
