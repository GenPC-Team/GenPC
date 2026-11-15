"""Compose Blender renders in the existing paper comparison figure layout.

This matches scripts/render_custom_easy3d.py: 600px square cells, a 70px
heading band, NimbusRoman-Bold vector headings, and no row labels or gutters.
The per-case shared camera/frame is fixed during the Blender render itself.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image


ROOT = Path(__file__).resolve().parents[1] / "comparison" / "blender_rendering"
FONT = ROOT.parent / "tools/paper_fonts/usr/share/fonts/opentype/urw-base35/NimbusRoman-Bold.otf"
LABELS = {"input": "Input", "CompAgent_texture": "Ours"}
CELL = 600
HEADER = 70
DPI = 300


def compose(dataset: str, *, base_dir: Path = ROOT) -> dict:
    root = base_dir / dataset
    settings = json.loads((root / "camera_settings.json").read_text())
    render_manifest = json.loads((root / "renders/render_manifest.json").read_text())
    methods = next(iter(settings.values())).get(
        "methods", ["input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "CompAgent_texture"]
    )
    if any(cfg.get("methods", methods) != methods for cfg in settings.values()):
        raise ValueError(f"{dataset}: inconsistent columns")
    if set(settings) != set(render_manifest):
        raise ValueError(f"{dataset}: render manifest case mismatch")

    selection_path = root / "figure_cases.json"
    cases = json.loads(selection_path.read_text()) if selection_path.exists() else list(settings)
    if not isinstance(cases, list) or len(cases) != len(set(cases)) or not cases or any(case not in settings for case in cases):
        raise ValueError(f"{dataset}: invalid figure case selection")
    override_path = root / "figure_panel_overrides.json"
    panel_overrides = json.loads(override_path.read_text()) if override_path.exists() else {}
    if any(case not in cases or any(method not in methods for method in overrides)
           for case, overrides in panel_overrides.items()):
        raise ValueError(f"{dataset}: invalid figure panel override")

    canvas = Image.new("RGB", (CELL * len(methods), HEADER + CELL * len(cases)), "white")
    records = []
    for row, case in enumerate(cases):
        entry = render_manifest[case]
        if entry["resolution"] != 1400 or entry["samples"] != 128:
            raise ValueError(f"{dataset}/{case}: unexpected rendering settings")
        sources = []
        for col, method in enumerate(methods):
            path = (root / panel_overrides[case][method] if method in panel_overrides.get(case, {})
                    else root / "renders" / case / f"{method}.png")
            with Image.open(path) as image:
                if image.size != (1400, 1400) or image.mode != "RGBA":
                    raise ValueError(f"Unexpected render format: {path}: {image.size}, {image.mode}")
                if image.getchannel("A").getbbox() is None:
                    raise ValueError(f"Empty render: {path}")
                tile = Image.new("RGBA", image.size, "white")
                tile.alpha_composite(image)
                tile = tile.convert("RGB").resize((CELL, CELL), Image.Resampling.LANCZOS)
            canvas.paste(tile, (col * CELL, HEADER + row * CELL))
            sources.append({"method": method, "path": str(path.resolve()),
                            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        records.append({"case": case, "images": sources})

    output = root / "output"
    output.mkdir(exist_ok=True)
    pdf_path = output / f"{dataset}_blender_comparison.pdf"
    png_path = output / f"{dataset}_blender_comparison.png"
    raw = BytesIO()
    canvas.save(raw, format="PNG")
    pdf = pymupdf.open()
    page = pdf.new_page(width=canvas.width * 72 / DPI, height=canvas.height * 72 / DPI)
    page.insert_image(page.rect, stream=raw.getvalue())
    page.insert_font(fontname="NimbusRomanBold", fontfile=str(FONT))
    heading_font = pymupdf.Font(fontfile=str(FONT))
    font_size = 19.0 / 1260.0 * page.rect.width
    for col, method in enumerate(methods):
        label = LABELS.get(method, method)
        text_width = heading_font.text_length(label, fontsize=font_size)
        x = (col + 0.5) * CELL * 72 / DPI - text_width / 2
        page.insert_text((x, 12.8), label, fontname="NimbusRomanBold", fontsize=font_size)
    pdf.save(pdf_path, deflate=True)
    page.get_pixmap(matrix=pymupdf.Matrix(DPI / 72, DPI / 72)).save(png_path)
    pdf.close()

    result = {"dataset": dataset, "columns": [LABELS.get(m, m) for m in methods],
              "cases": records, "cell_pixels": [CELL, CELL], "header_pixels": HEADER,
              "font": str(FONT), "font_size_pdf_pt": font_size,
              "composition": "Same paper grid as Easy3D figure; white alpha composite; no row crop or geometry edits",
              "png": str(png_path.resolve()), "pdf": str(pdf_path.resolve())}
    (output / "layout_manifest.json").write_text(json.dumps(result, indent=2))
    print(f"{dataset}: {len(records)} x {len(methods)} -> {pdf_path}, {png_path}", flush=True)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("datasets", nargs="*", default=["sketchfab", "redwood", "scannet"])
    parser.add_argument("--base-dir", type=Path, default=ROOT)
    args = parser.parse_args()
    for name in args.datasets:
        compose(name, base_dir=args.base_dir.resolve())
