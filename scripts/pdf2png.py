"""Convert auto.pdf / s100.pdf in a render folder to PNG pages: <name>_<page>.png."""
import sys
sys.stdout.reconfigure(encoding='utf-8')
from pathlib import Path

import pymupdf

out = Path(sys.argv[1])
dpi = int(sys.argv[2]) if len(sys.argv) > 2 else 110
for name in ("auto", "s100"):
    pdf = out / f"{name}.pdf"
    if not pdf.exists():
        continue
    doc = pymupdf.open(pdf)
    for i, page in enumerate(doc, 1):
        page.get_pixmap(dpi=dpi).save(out / f"{name}_{i}.png")
    size = doc[0].rect if len(doc) else None
    sheet = f", sheet {size.width * 25.4 / 72:.1f} x {size.height * 25.4 / 72:.1f} mm" if size else ""
    print(f"{name}: {len(doc)} page(s) -> {name}_1..{len(doc)}.png{sheet}")
