"""Make one paper-style comparison row per LiDAR case and selection overviews."""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "comparison/blender_rendering"
FONT = ROOT / "comparison/tools/paper_fonts/usr/share/fonts/opentype/urw-base35/NimbusRoman-Bold.otf"
METHODS = ["input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "CompAgent_texture"]
LABELS = ["Input", "PoinTr", "SnowflakeNet", "AdaPoinTr", "ComPC", "Ours"]
CELL, HEADER, DPI = 600, 70, 300
PER_OVERVIEW = 8


def make_case(dataset: str, sid: str, settings: dict, render: dict, output: Path) -> dict:
    pdf_file = output / f"{sid}.pdf"
    png_file = output / f"{sid}.png"
    reuse = False
    if pdf_file.is_file() and png_file.is_file():
        try:
            with Image.open(png_file) as old_png, pymupdf.open(pdf_file) as old_pdf:
                reuse = (old_png.size == (CELL * len(METHODS), HEADER + CELL)
                         and len(old_pdf) == 1
                         and old_pdf[0].get_text().splitlines() == LABELS)
        except Exception:
            reuse = False
    canvas = None if reuse else Image.new("RGB", (CELL * len(METHODS), HEADER + CELL), "white")
    panels = []
    for column, method in enumerate(METHODS):
        source = BASE / dataset / "renders" / sid / f"{method}.png"
        if not reuse:
            with Image.open(source) as im:
                if im.size != (1400, 1400) or im.mode != "RGBA" or im.getchannel("A").getbbox() is None:
                    raise ValueError(f"Invalid render: {source}")
                tile = Image.new("RGBA", im.size, "white")
                tile.alpha_composite(im)
                tile = tile.convert("RGB").resize((CELL, CELL), Image.Resampling.LANCZOS)
            canvas.paste(tile, (column * CELL, HEADER))
        panels.append({"method": method, "path": str(source.resolve()),
                       "sha256": hashlib.sha256(source.read_bytes()).hexdigest()})

    if not reuse:
        raw = BytesIO()
        canvas.save(raw, format="PNG")
        pdf = pymupdf.open()
        page = pdf.new_page(width=canvas.width * 72 / DPI, height=canvas.height * 72 / DPI)
        page.insert_image(page.rect, stream=raw.getvalue())
        page.insert_font(fontname="NimbusRomanBold", fontfile=str(FONT))
        font = pymupdf.Font(fontfile=str(FONT))
        size = 19.0 / 1260.0 * page.rect.width
        for column, label in enumerate(LABELS):
            x = (column + 0.5) * CELL * 72 / DPI - font.text_length(label, fontsize=size) / 2
            page.insert_text((x, 12.8), label, fontname="NimbusRomanBold", fontsize=size)
        pdf.save(pdf_file, deflate=True)
        page.get_pixmap(matrix=pymupdf.Matrix(DPI / 72, DPI / 72)).save(png_file)
        pdf.close()
    return {"dataset": dataset, "case": sid, "category": settings["category"],
            "columns": LABELS, "panels": panels, "render": render,
            "pdf": str(pdf_file.resolve()), "png": str(png_file.resolve())}


def make_overviews(dataset: str, records: list[dict], output: Path) -> None:
    font = ImageFont.truetype(str(FONT), 24)
    page_pdf = pymupdf.open()
    links = []
    for start in range(0, len(records), PER_OVERVIEW):
        group = records[start:start + PER_OVERVIEW]
        row_height = 385
        sheet = Image.new("RGB", (1800, row_height * len(group) + 20), "white")
        draw = ImageDraw.Draw(sheet)
        for offset, record in enumerate(group):
            number = start + offset + 1
            y = offset * row_height
            draw.text((10, y + 5), f"{dataset.upper()} {number:02d}/{len(records)}  {record['case']}", font=font, fill="black")
            with Image.open(record["png"]) as im:
                preview = im.resize((1800, 335), Image.Resampling.LANCZOS)
            sheet.paste(preview, (0, y + 35))
        filename = f"overview_{start // PER_OVERVIEW + 1:02d}.png"
        path = output / filename
        sheet.save(path)
        page = page_pdf.new_page(width=sheet.width * 72 / DPI, height=sheet.height * 72 / DPI)
        with BytesIO() as data:
            sheet.save(data, format="PNG")
            page.insert_image(page.rect, stream=data.getvalue())
        links.append(f'<p><a href="{html.escape(filename)}">{html.escape(filename)}</a></p><img src="{html.escape(filename)}" width="900">')
    page_pdf.save(output / f"{dataset}_selection_overview.pdf", deflate=True)
    page_pdf.close()
    case_links = "\n".join(f'<li><a href="cases/{html.escape(r["case"])}.pdf">{html.escape(r["case"])}</a> '
                           f'(<a href="cases/{html.escape(r["case"])}.png">PNG</a>)</li>' for r in records)
    (output / "index.html").write_text("<!doctype html><html><meta charset='utf-8'><title>" + dataset.upper() +
                                       " Blender comparison gallery</title><body><h1>" + dataset.upper() +
                                       " Blender comparison gallery</h1>" + "\n".join(links) +
                                       "<h2>Cases</h2><ol>" + case_links + "</ol></body></html>")
    with (output / "selection_index.csv").open("w", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["number", "dataset", "case", "category", "pdf", "png"])
        for number, record in enumerate(records, 1):
            writer.writerow([number, dataset, record["case"], record["category"], record["pdf"], record["png"]])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("datasets", nargs="*")
    args = parser.parse_args()
    if any(name not in {"kitti", "waymo"} for name in args.datasets):
        parser.error("datasets must be kitti or waymo")
    for dataset in args.datasets or ["kitti", "waymo"]:
        folder = BASE / dataset
        settings = json.loads((folder / "camera_settings.json").read_text())
        renders = json.loads((folder / "renders/render_manifest.json").read_text())
        if set(settings) != set(renders):
            raise ValueError(f"{dataset}: missing render cases")
        output = folder / "output"
        cases = output / "cases"
        cases.mkdir(parents=True, exist_ok=True)
        records = []
        for number, (sid, config) in enumerate(settings.items(), 1):
            render = renders[sid]
            if render["resolution"] != 1400 or render["samples"] != 128 or config["methods"] != METHODS:
                raise ValueError(f"Unexpected render settings: {sid}")
            records.append(make_case(dataset, sid, config, render, cases))
            print("COMPOSED", dataset, number, sid, flush=True)
        make_overviews(dataset, records, output)
        (output / "gallery_manifest.json").write_text(json.dumps({"dataset": dataset, "cases": records,
            "layout": {"cell_px": CELL, "header_px": HEADER, "font": str(FONT), "dpi": DPI,
                       "method": "same paper grid as Easy3D figures"}}, indent=2))
        print("GALLERY_DONE", dataset, len(records), flush=True)


if __name__ == "__main__":
    main()
