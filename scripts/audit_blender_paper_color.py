"""Measure color and provenance of the new Ours paper panels before replacement."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
VARIANT = BASE / "paper_color_20261114"
DATASETS = ("scannet", "redwood", "sketchfab", "custom_2")


def measures(rgb: np.ndarray) -> dict:
    rgb = rgb.astype(np.float32)
    if rgb.max() > 1:
        rgb /= 255
    maximum, minimum = rgb.max(axis=1), rgb.min(axis=1)
    saturation = np.divide(maximum - minimum, maximum,
                           out=np.zeros_like(maximum), where=maximum > 0)
    colorful = (saturation > 0.25) & (maximum > 0.2)
    return {"saturation_mean": round(float(saturation.mean()), 4),
            "value_mean": round(float(maximum.mean()), 4),
            "colorful_fraction": round(float(colorful.mean()), 4),
            "dark_fraction": round(float((maximum < 0.2).mean()), 4),
            "rgb_mean": [round(float(value), 4) for value in rgb.mean(axis=0)]}


def panel(path: Path) -> dict:
    rgba = np.asarray(Image.open(path).convert("RGBA"))
    return measures(rgba[rgba[:, :, 3] > 128, :3])


def geometry_drift(old: np.ndarray, new: np.ndarray) -> dict:
    scale = float(np.linalg.norm(np.ptp(old, axis=0)))
    if scale <= 0:
        raise ValueError("Degenerate old cloud")
    a = cKDTree(new).query(old, workers=4)[0]
    b = cKDTree(old).query(new, workers=4)[0]
    return {"symmetric_mean_over_old_diagonal": round(float((a.mean() + b.mean()) / (2 * scale)), 5),
            "center_shift_over_old_diagonal": round(float(np.linalg.norm(old.mean(axis=0) - new.mean(axis=0)) / scale), 5)}


def main() -> None:
    rows = []
    for dataset in DATASETS:
        base, variant = BASE / dataset, VARIANT / dataset
        if not (variant / "camera_settings.json").is_file():
            continue
        old_settings = json.loads((base / "camera_settings.json").read_text())
        new_settings = json.loads((variant / "camera_settings.json").read_text())
        for case in old_settings:
            if case not in new_settings:
                continue
            old = np.load(base / "data" / case / "CompAgent_texture.npz")
            new = np.load(variant / "data" / case / "CompAgent_texture.npz")
            source = json.loads((variant / "data_manifest.json").read_text())[case]
            source_file = Path(source["source"])
            if hashlib.sha256(source_file.read_bytes()).hexdigest() != source["source_sha256"]:
                raise ValueError(f"Source PLY changed: {dataset}/{case}")
            record = {"dataset": dataset, "case": case, "source_ply": str(source_file),
                      "source_sha256": source["source_sha256"],
                      "old_cloud": measures(old["colors"]),
                      "new_cloud": measures(new["colors"]),
                      "geometry_drift": geometry_drift(old["points"], new["points"])}
            new_panel = variant / "renders" / case / "CompAgent_texture.png"
            if new_panel.is_file():
                record["old_panel"] = panel(base / "renders" / case / "CompAgent_texture.png")
                record["new_panel"] = panel(new_panel)
            rows.append(record)
    output = VARIANT / "color_audit.json"
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n")
    with (VARIANT / "color_audit.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("dataset", "case", "old_colorful", "new_colorful",
                         "old_value", "new_value", "old_panel_colorful", "new_panel_colorful"))
        for row in rows:
            writer.writerow((row["dataset"], row["case"],
                             row["old_cloud"]["colorful_fraction"],
                             row["new_cloud"]["colorful_fraction"],
                             row["old_cloud"]["value_mean"], row["new_cloud"]["value_mean"],
                             row.get("old_panel", {}).get("colorful_fraction"),
                             row.get("new_panel", {}).get("colorful_fraction")))
    print("AUDITED", len(rows), output, flush=True)


if __name__ == "__main__":
    main()
