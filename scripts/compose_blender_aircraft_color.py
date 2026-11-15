"""Compose the 40-view Aircraft Ours gallery from verified bpy panels."""

from __future__ import annotations

import hashlib
import json
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
DATA = BASE / "aircraft"
FONT = ROOT / "comparison/tools/paper_fonts/usr/share/fonts/opentype/urw-base35/NimbusRoman-Bold.otf"
CELL = 600
LABEL = 150
HEADER = 70
DPI = 300
GROUPS = (("J-15", "J-15"), ("J-35", "J-35"),
          ("J-36", "J-36"), ("Y-20", "运-20"))
ANGLES = ((0, 20), (45, -20), (90, 20), (135, -20), (180, 20),
          (225, -20), (270, 20), (315, -20), (22.5, 70), (202.5, -70))


def main() -> None:
    configs = json.loads((DATA / "camera_settings.json").read_text())
    render = json.loads((DATA / "renders/render_manifest.json").read_text())
    if len(configs) != 40 or set(configs) != set(render):
        raise ValueError("Aircraft gallery requires all 40 configured/rendered cases")
    canvas = Image.new("RGB", (LABEL + 10 * CELL, HEADER + 4 * CELL), "white")
    records = []
    for row, (label, prefix) in enumerate(GROUPS):
        for col in range(10):
            case = f"{prefix}_view{col:02d}"
            if render[case]["resolution"] != 1400 or render[case]["samples"] != 128:
                raise ValueError(f"Unexpected bpy settings: {case}")
            panel = DATA / "renders" / case / "CompAgent_texture.png"
            with Image.open(panel) as image:
                if image.size != (1400, 1400) or image.mode != "RGBA" or image.getchannel("A").getbbox() is None:
                    raise ValueError(f"Invalid Aircraft panel: {panel}")
                tile = Image.new("RGBA", image.size, "white")
                tile.alpha_composite(image)
                tile = tile.convert("RGB").resize((CELL, CELL), Image.Resampling.LANCZOS)
            canvas.paste(tile, (LABEL + col * CELL, HEADER + row * CELL))
            records.append({"case": case, "panel": str(panel),
                            "sha256": hashlib.sha256(panel.read_bytes()).hexdigest()})
    raw = BytesIO()
    canvas.save(raw, format="PNG")
    output = DATA / "output"
    output.mkdir(parents=True, exist_ok=True)
    pdf_path = output / "aircraft40_ours_blender_color.pdf"
    png_path = output / "aircraft40_ours_blender_color.png"
    pdf = pymupdf.open()
    page = pdf.new_page(width=canvas.width * 72 / DPI, height=canvas.height * 72 / DPI)
    page.insert_image(page.rect, stream=raw.getvalue())
    page.insert_font(fontname="NimbusRomanBold", fontfile=str(FONT))
    font = pymupdf.Font(fontfile=str(FONT))
    for col in range(10):
        azimuth, elevation = ANGLES[col]
        title = f"{azimuth:g}° / {elevation:+g}°"
        width = font.text_length(title, fontsize=16)
        x = (LABEL + (col + .5) * CELL) * 72 / DPI - width / 2
        page.insert_text((x, 13.5), title, fontname="NimbusRomanBold", fontsize=16)
    for row, (label, _) in enumerate(GROUPS):
        width = font.text_length(label, fontsize=18)
        x = LABEL * 72 / DPI / 2 - width / 2
        y = (HEADER + (row + .5) * CELL) * 72 / DPI + 6
        page.insert_text((x, y), label, fontname="NimbusRomanBold", fontsize=18)
    pdf.save(pdf_path, deflate=True)
    page.get_pixmap(matrix=pymupdf.Matrix(DPI / 72, DPI / 72)).save(png_path)
    pdf.close()
    manifest = {"cases": records, "groups": GROUPS,
                "columns": [f"{az:g}° / {el:+g}°" for az, el in ANGLES],
                "column_angles": "azimuth / elevation in degrees",
                "rendering": "bpy/Cycles 1400px 128 samples, existing point-sphere method",
                "pdf": str(pdf_path), "png": str(png_path)}
    (output / "layout_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(f"Aircraft 40-view Ours gallery: {png_path}", flush=True)


if __name__ == "__main__":
    main()
