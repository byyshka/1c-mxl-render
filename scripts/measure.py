"""Measure a rendered PDF in millimetres: border line positions and every text span.

Usage: python -I measure.py <file.pdf> [sheet] [--crop y0_mm y1_mm out.png]
All sheets are printed unless a sheet number is given; --crop works on one sheet (the first by default).
Use s100.pdf (100 % scale) to compare against a paper original or a docx.
"""
import sys
sys.stdout.reconfigure(encoding='utf-8')

import pymupdf

MM = 25.4 / 72


def mm(v):
    return round(v * MM, 2)


args = sys.argv[1:]
doc = pymupdf.open(args[0])
page_arg = int(args[1]) if len(args) > 1 and args[1].isdigit() else None
print(f"{len(doc)} sheet(s), sheet size {mm(doc[0].rect.width)} x {mm(doc[0].rect.height)} mm. A form wider or "
      "taller than the printable area is split into several sheets at 100 %; read them all.")

if "--crop" in args:
    page = doc[(page_arg or 1) - 1]
    i = args.index("--crop")
    y0, y1, target = float(args[i + 1]), float(args[i + 2]), args[i + 3]
    clip = pymupdf.Rect(0, y0 / MM, page.rect.width, y1 / MM)
    page.get_pixmap(dpi=200, clip=clip).save(target)
    print("crop saved:", target)
    sys.exit(0)

for number in ([page_arg] if page_arg else range(1, len(doc) + 1)):
    page = doc[number - 1]
    xs, ys = set(), set()
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0] == "l":
                a, b = item[1], item[2]
                if abs(a.x - b.x) < 0.1:
                    xs.add(mm(a.x))
                if abs(a.y - b.y) < 0.1:
                    ys.add(mm(a.y))
            elif item[0] == "re":
                r = item[1]
                xs.update([mm(r.x0), mm(r.x1)])
                ys.update([mm(r.y0), mm(r.y1)])
    print(f"=== sheet {number}")
    print("vertical lines x, mm:", sorted(xs))
    print("horizontal lines y, mm:", sorted(ys))
    print("text: x0 y0 y1 (mm) size font text")
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            for s in line["spans"]:
                x0, y0, _, y1 = s["bbox"]
                # A long span is shortened with a mark, so a cut name is never read as the whole cell.
                text = s["text"] if len(s["text"]) <= 60 else s["text"][:60] + f"… ({len(s['text'])} chars)"
                print(mm(x0), mm(y0), mm(y1), round(s["size"], 1), s["font"], text)