"""Compose selected bpy renders into the paper's Waymo/KITTI split figure."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
FONT = ROOT / "comparison/tools/paper_fonts/usr/share/fonts/opentype/urw-base35/NimbusRoman-Bold.otf"
METHODS = ["input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "CompAgent_texture"]
LABELS = ["Input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "Ours"]
CELL, HEADER, DIVIDER, DPI = 600, 70, 140, 300


def selected_rows(dataset: str, numbers: list[int]) -> list[dict]:
    index = BASE / dataset / "output/selection_index.csv"
    with index.open(newline="") as file:
        all_rows = list(csv.DictReader(file))
    settings = json.loads((BASE / dataset / "camera_settings.json").read_text())
    renders = json.loads((BASE / dataset / "renders/render_manifest.json").read_text())
    rows = []
    for number in numbers:
        if number < 1 or number > len(all_rows):
            raise ValueError(f"{dataset} selection number {number} is outside 1..{len(all_rows)}")
        item = all_rows[number - 1]
        if int(item["number"]) != number or item["dataset"] != dataset:
            raise ValueError(f"Selection index mismatch: {dataset} {number}")
        sid = item["case"]
        if sid not in settings or sid not in renders:
            raise ValueError(f"Missing render metadata: {dataset}/{sid}")
        if settings[sid]["methods"] != METHODS or renders[sid]["resolution"] != 1400 or renders[sid]["samples"] != 128:
            raise ValueError(f"Unexpected render protocol: {dataset}/{sid}")
        rows.append({"dataset": dataset, "number": number, "case": sid,
                     "category": item["category"], "camera": settings[sid], "render": renders[sid]})
    return rows


def compose(waymo: list[int], kitti: list[int], *, ours_root: Path | None = None,
            output_dir: Path | None = None) -> tuple[Path, Path]:
    rows = selected_rows("waymo", waymo) + selected_rows("kitti", kitti)
    if len(set((r["dataset"], r["case"]) for r in rows)) != len(rows):
        raise ValueError("Selection contains a duplicate case")
    if ours_root is not None:
        ours_root = ours_root.resolve()
        colored_manifests = {
            dataset: json.loads((ours_root / dataset / "renders/render_manifest.json").read_text())
            for dataset in ("waymo", "kitti")
        }
    canvas = Image.new("RGB", (len(METHODS) * CELL, HEADER + len(rows) * CELL + DIVIDER), "white")
    for row_index, record in enumerate(rows):
        y = HEADER + row_index * CELL + (DIVIDER if row_index >= len(waymo) else 0)
        record["panels"] = []
        for column, method in enumerate(METHODS):
            if ours_root is not None and method == "CompAgent_texture":
                source = ours_root / record["dataset"] / "renders" / record["case"] / f"{method}.png"
                rendered = colored_manifests[record["dataset"]][record["case"]]
                if rendered["resolution"] != 1400 or rendered["samples"] != 128:
                    raise ValueError(f"Unexpected colored render protocol: {record['case']}")
                if rendered["eye_raw"] != record["camera"]["eye_raw"] or rendered["up_raw"] != record["camera"]["up_raw"]:
                    raise ValueError(f"Colored render camera differs from baseline: {record['case']}")
                if rendered["common_center_render"] != record["render"]["common_center_render"] or rendered["ortho_scale"] != record["render"]["ortho_scale"]:
                    raise ValueError(f"Colored render framing differs from baseline: {record['case']}")
                record["colored_render"] = rendered
            else:
                source = BASE / record["dataset"] / "renders" / record["case"] / f"{method}.png"
            with Image.open(source) as image:
                if image.size != (1400, 1400) or image.mode != "RGBA" or image.getchannel("A").getbbox() is None:
                    raise ValueError(f"Invalid Blender panel: {source}")
                tile = Image.new("RGBA", image.size, "white")
                tile.alpha_composite(image)
                tile = tile.convert("RGB").resize((CELL, CELL), Image.Resampling.LANCZOS)
            canvas.paste(tile, (column * CELL, y))
            record["panels"].append({"method": method, "path": str(source.resolve()),
                                     "sha256": hashlib.sha256(source.read_bytes()).hexdigest()})

    output = output_dir.resolve() if output_dir is not None else BASE / "lidar_selected/output"
    output.mkdir(parents=True, exist_ok=True)
    stem = "waymo6_kitti2_blender_color_comparison" if ours_root is not None else "waymo6_kitti2_blender_comparison"
    pdf_file = output / f"{stem}.pdf"
    png_file = output / f"{stem}.png"
    raw = BytesIO()
    canvas.save(raw, format="PNG")
    pdf = pymupdf.open()
    page = pdf.new_page(width=canvas.width * 72 / DPI, height=canvas.height * 72 / DPI)
    page.insert_image(page.rect, stream=raw.getvalue())
    page.insert_font(fontname="NimbusRomanBold", fontfile=str(FONT))
    font = pymupdf.Font(fontfile=str(FONT))
    heading_size = 19.0 / 1260.0 * page.rect.width
    for column, label in enumerate(LABELS):
        x = (column + 0.5) * CELL * 72 / DPI - font.text_length(label, fontsize=heading_size) / 2
        page.insert_text((x, 12.8), label, fontname="NimbusRomanBold", fontsize=heading_size)

    line_y = (HEADER + len(waymo) * CELL + DIVIDER / 2) * 72 / DPI
    inset = page.rect.width * 0.012
    page.draw_line((inset, line_y), (page.rect.width - inset, line_y),
                   color=(0.46662, 0.46671, 0.46662), width=1.2, dashes="[8.4 6] 0")
    label_size = 10.4
    label_x = page.rect.width * 17.3 / 1080
    page.insert_text((label_x, line_y - 4.2), "Waymo", fontname="NimbusRomanBold", fontsize=label_size)
    page.insert_text((label_x, line_y + 11.8), "KITTI", fontname="NimbusRomanBold", fontsize=label_size)
    pdf.save(pdf_file, deflate=True)
    page.get_pixmap(matrix=pymupdf.Matrix(DPI / 72, DPI / 72)).save(png_file)
    pdf.close()

    manifest = {"selection": {"waymo": waymo, "kitti": kitti}, "columns": LABELS,
                "colored_ours_root": str(ours_root) if ours_root is not None else None,
                "rows": rows, "pdf": str(pdf_file.resolve()), "png": str(png_file.resolve()),
                "layout": {"cell_pixels": CELL, "header_pixels": HEADER, "divider_pixels": DIVIDER,
                           "dpi": DPI, "font": str(FONT), "line": "vector dashed gray, Waymo above and KITTI below",
                           "source_layout": "/data/project/cr/6a9d3c13ef7497da3b2b55b5/figs/exp_waymo_selected_comparison.pdf"}}
    (output / "selection_manifest.json").write_text(json.dumps(manifest, indent=2))
    print(f"COMPOSED {len(rows)} rows x {len(METHODS)} methods -> {pdf_file}")
    return pdf_file, png_file


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--waymo", nargs="+", type=int, default=[7, 10, 23, 11, 36, 54])
    parser.add_argument("--kitti", nargs="+", type=int, default=[13, 6])
    parser.add_argument("--ours-root", type=Path, help="Alternate bpy renders for the Ours column")
    parser.add_argument("--output-dir", type=Path, help="Separate destination for a variant figure")
    args = parser.parse_args()
    if args.ours_root is not None and args.output_dir is None:
        parser.error("--ours-root requires --output-dir to preserve the baseline figure")
    compose(args.waymo, args.kitti, ours_root=args.ours_root, output_dir=args.output_dir)


if __name__ == "__main__":
    main()
