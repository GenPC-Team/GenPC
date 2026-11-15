"""Verify the 40-view Aircraft color gallery and save per-case color statistics."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import numpy as np
import open3d as o3d
from PIL import Image

from audit_blender_paper_color import measures, panel

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "workspace/paper_color_prior_20261114"
GALLERY = ROOT / "comparison/blender_rendering/aircraft"


def main() -> None:
    queue = [row for row in json.loads((RUNS / "queue.json").read_text())
             if row["dataset"] == "aircraft"]
    sources = json.loads((GALLERY / "data_manifest.json").read_text())
    renders = json.loads((GALLERY / "renders/render_manifest.json").read_text())
    layout = json.loads((GALLERY / "output/layout_manifest.json").read_text())
    layout_hashes = {row["case"]: row["sha256"] for row in layout["cases"]}
    if len(queue) != 40 or set(sources) != set(renders) or set(renders) != set(layout_hashes):
        raise ValueError("Aircraft 40-case gallery is incomplete")
    records = []
    for row in queue:
        case = row["case"]
        source = Path(sources[case]["source"])
        expected = sources[case]["source_sha256"]
        if hashlib.sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError(f"Source PLY hash mismatch: {case}")
        old = Path(row["old_run"]) / "fusion/observation_anchored_fused_100k_pixal_texture.ply"
        old_cloud = o3d.io.read_point_cloud(str(old))
        new_cloud = o3d.io.read_point_cloud(str(source))
        if len(old_cloud.points) != 100000 or len(new_cloud.points) != 100000:
            raise ValueError(f"Unexpected source cloud size: {case}")
        display = np.load(GALLERY / "data" / case / "CompAgent_texture.npz")
        if display["points"].shape != (16384, 3) or display["colors"].shape != (16384, 3):
            raise ValueError(f"Unexpected display cloud size: {case}")
        render = renders[case]
        image_path = GALLERY / "renders" / case / "CompAgent_texture.png"
        if render["resolution"] != 1400 or render["samples"] != 128:
            raise ValueError(f"Unexpected render settings: {case}")
        if hashlib.sha256(image_path.read_bytes()).hexdigest() != layout_hashes[case]:
            raise ValueError(f"Panel hash mismatch: {case}")
        with Image.open(image_path) as image:
            if image.size != (1400, 1400) or image.mode != "RGBA" or image.getchannel("A").getbbox() is None:
                raise ValueError(f"Invalid panel: {case}")
        old_color = measures(np.asarray(old_cloud.colors))
        new_color = measures(np.asarray(new_cloud.colors))
        records.append({"case": case, "old_color": old_color, "new_color": new_color,
                        "panel_color": panel(image_path), "source_ply": str(source),
                        "source_sha256": expected, "panel": str(image_path),
                        "panel_sha256": layout_hashes[case]})
    output = GALLERY / "output"
    (output / "color_audit.json").write_text(json.dumps(records, ensure_ascii=False, indent=2) + "\n")
    with (output / "color_audit.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("case", "old_colorful_fraction", "new_colorful_fraction",
                         "old_value_mean", "new_value_mean", "panel_colorful_fraction"))
        for record in records:
            writer.writerow((record["case"], record["old_color"]["colorful_fraction"],
                             record["new_color"]["colorful_fraction"],
                             record["old_color"]["value_mean"],
                             record["new_color"]["value_mean"],
                             record["panel_color"]["colorful_fraction"]))
    improved = sum(r["new_color"]["colorful_fraction"] > r["old_color"]["colorful_fraction"]
                   for r in records)
    print(f"AUDITED aircraft {len(records)}; colorful fraction improved {improved}/{len(records)}")


if __name__ == "__main__":
    main()
