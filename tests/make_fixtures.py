"""Build test documents that exercise every judgement the skill has to make.

    python -P tests/make_fixtures.py

Writes tests/out/fixture.pdf and tests/out/fixture.docx. Each contains:
several heading levels, a large numeric table, a small table, a chart
(meaningful image), a decorative divider, a short typeable URL, a long
tracking URL, a QR code holding a long URL, acronyms and a hard name, and
(PDF only) a running footer with page numbers.
"""

import subprocess
from pathlib import Path

import pymupdf
import zxingcpp
from PIL import Image, ImageDraw

OUT = Path(__file__).resolve().parent / "out"
OUT.mkdir(exist_ok=True)

SHORT_URL = "https://example.org"
LONG_URL = ("https://forms.example-survey-platform.com/r/annual-feedback-2026/respond"
            "?utm_source=newsletter&token=9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822c")


def make_images() -> dict:
    chart = Image.new("RGB", (600, 360), "white")
    d = ImageDraw.Draw(chart)
    for i, (label, value) in enumerate([("2023", 120), ("2024", 180), ("2025", 260)]):
        x = 80 + i * 170
        d.rectangle([x, 320 - value, x + 100, 320], fill=(40, 90, 160))
        d.text((x + 35, 330), label, fill="black")
        d.text((x + 35, 300 - value), str(value), fill="black")
    d.text((180, 15), "Volunteers per year", fill="black")
    chart.save(OUT / "chart.png")

    divider = Image.new("RGB", (800, 40), "white")
    dd = ImageDraw.Draw(divider)
    for x in range(0, 800, 40):
        dd.ellipse([x + 10, 10, x + 30, 30], fill=(200, 170, 60))
    divider.save(OUT / "divider.png")

    qr = zxingcpp.create_barcode(LONG_URL, zxingcpp.BarcodeFormat.QRCode)
    Image.fromarray(qr.to_image(scale=6)).save(OUT / "qr.png") if hasattr(qr, "to_image") else \
        Image.fromarray(zxingcpp.write_barcode(zxingcpp.BarcodeFormat.QRCode, LONG_URL, 300, 300)).save(OUT / "qr.png")
    return {"chart": OUT / "chart.png", "divider": OUT / "divider.png", "qr": OUT / "qr.png"}


BIG_TABLE = [["Region", "Q1", "Q2", "Q3", "Q4", "Total"]] + [
    [f"Region {n}", *(str(100 + n * k) for k in (3, 5, 7, 11)), str(sum(100 + n * k for k in (3, 5, 7, 11)))]
    for n in range(1, 13)
]


def make_pdf(img: dict) -> None:
    doc = pymupdf.open()
    footer = "Harbourview Community Trust | Annual Report 2025"

    def new_page():
        page = doc.new_page()
        n = len(doc)
        page.insert_text((72, 770), footer, fontsize=8)
        page.insert_text((520, 770), f"Page {n}", fontsize=8)
        return page

    p = new_page()
    y = 90
    p.insert_text((72, y), "Annual Report 2025", fontsize=24, fontname="hebo"); y += 40
    p.insert_image(pymupdf.Rect(72, y, 540, y + 24), filename=str(img["divider"])); y += 50
    p.insert_text((72, y), "1. Message from the Chair", fontsize=16, fontname="hebo"); y += 28
    body = ("This year the HCT grew its volunteer base with support from the SSHRC and our partners "
            "at Gaëtan Lévesque Hall. Our Wi-Fi hub programme reached 1,200 households, up 35% from 2024.")
    p.insert_textbox(pymupdf.Rect(72, y, 540, y + 60), body, fontsize=11); y += 70
    p.insert_text((72, y), "1.1 Volunteers", fontsize=13, fontname="hebo"); y += 22
    p.insert_textbox(pymupdf.Rect(72, y, 540, y + 40),
                     "Figure 1 shows volunteer numbers for the last three years.", fontsize=11); y += 40
    p.insert_image(pymupdf.Rect(72, y, 372, y + 180), filename=str(img["chart"])); y += 200
    p.insert_text((72, y), "Learn more at example.org.", fontsize=11)
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(140, y - 10, 200, y + 2), "uri": SHORT_URL})

    p = new_page()
    y = 90
    p.insert_text((72, y), "2. Finances", fontsize=16, fontname="hebo"); y += 24
    p.insert_textbox(pymupdf.Rect(72, y, 540, y + 30), "Quarterly spending by region appears below.", fontsize=11)
    y += 30
    col_w, row_h = 75, 16
    for r, row in enumerate(BIG_TABLE):
        for c, cell in enumerate(row):
            rect = pymupdf.Rect(72 + c * col_w, y + r * row_h, 72 + (c + 1) * col_w, y + (r + 1) * row_h)
            p.draw_rect(rect, width=0.5)
            p.insert_textbox(rect + (3, 2, 0, 0), cell, fontsize=8)
    y += len(BIG_TABLE) * row_h + 30
    p.insert_text((72, y), "3. Tell us what you think", fontsize=16, fontname="hebo"); y += 24
    p.insert_textbox(pymupdf.Rect(72, y, 540, y + 30), "Scan the code to complete our survey.", fontsize=11)
    p.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, y, 300, y + 14), "uri": LONG_URL})
    y += 30
    p.insert_image(pymupdf.Rect(72, y, 192, y + 120), filename=str(img["qr"]))

    doc.set_metadata({"title": "Annual Report 2025"})
    doc.save(OUT / "fixture.pdf")


def make_docx(img: dict) -> None:
    rows = "\n".join("| " + " | ".join(r) + " |" for r in BIG_TABLE[1:])
    md = f"""---
title: Annual Report 2025
---

# Annual Report 2025

![]({img['divider'].as_posix()})

## 1. Message from the Chair

This year the HCT grew its volunteer base with support from the SSHRC and our partners at
Gaëtan Lévesque Hall. Our Wi-Fi hub programme reached 1,200 households, up 35% from 2024.

### 1.1 Volunteers

![Bar chart of volunteers per year: 120 in 2023, 180 in 2024, 260 in 2025]({img['chart'].as_posix()})

Learn more at [example.org]({SHORT_URL}).

| Contact | Phone |
|---|---|
| Office | 555-0100 |

## 2. Finances

| {' | '.join(BIG_TABLE[0])} |
|{'---|' * len(BIG_TABLE[0])}
{rows}

## 3. Tell us what you think

[Complete our survey]({LONG_URL}).

![]({img['qr'].as_posix()})
"""
    src = OUT / "fixture-src.md"
    src.write_text(md, encoding="utf-8")
    subprocess.run(["pandoc", str(src), "-o", str(OUT / "fixture.docx")], check=True)


if __name__ == "__main__":
    images = make_images()
    make_pdf(images)
    make_docx(images)
    print(f"Wrote {OUT / 'fixture.pdf'} and {OUT / 'fixture.docx'}")
