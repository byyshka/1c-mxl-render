"""Dump the geometry of a docx print blank in millimetres, so a 1C layout can copy it exactly.

Usage: python -I docx-dims.py <blank.docx>
Prints page size and margins, default font, every paragraph (alignment, indent, font size, bold,
underline, text), every table (grid columns, row heights, borders) and header/footer pictures with
their size. Extract the pictures themselves with: python -I -m zipfile -e blank.docx <dir>
"""
import re
import sys
sys.stdout.reconfigure(encoding='utf-8')
import zipfile

TW = 25.4 / 1440       # twips -> mm
EMU = 1 / 36000        # EMU -> mm


def tw(v):
    return round(int(v) * TW, 1)


z = zipfile.ZipFile(sys.argv[1])
doc = z.read("word/document.xml").decode("utf-8")
styles = z.read("word/styles.xml").decode("utf-8")

# Attributes in any order; a document without them (rare) gets "?" instead of a crash.
page = re.search(r"<w:pgSz ([^>]*?)/?>", doc)
size = dict(re.findall(r'w:(\w+)="(\d+)"', page[1])) if page else {}
print(f"page: {tw(size['w']) if 'w' in size else '?'} x {tw(size['h']) if 'h' in size else '?'} mm")
m = re.search(r"<w:pgMar ([^>]*?)/?>", doc)
print("margins mm:", {k: tw(v) for k, v in re.findall(r'w:(\w+)="(-?\d+)"', m[1])} if m else "?")
fonts = re.findall(r'<w:rFonts w:ascii="([^"]+)"', styles)
size = re.search(r'w:default="1" w:styleId="[^"]*">.*?<w:sz w:val="(\d+)"', styles, re.S)
print("default font:", fonts[:1], "size pt:", int(size[1]) / 2 if size else "?")
sp = re.search(r'w:default="1" w:styleId="[^"]*">.*?<w:spacing ([^>]*)/>', styles, re.S)
print("normal paragraph spacing (twips; line 240 = single):", sp[1] if sp else "-")

body = re.search(r"<w:body>(.*)</w:body>", doc, re.S)[1]
for part in re.split(r"(<w:tbl>.*?</w:tbl>)", body, flags=re.S):
    if part.startswith("<w:tbl>"):
        grid = [tw(g) for g in re.findall(r'<w:gridCol w:w="(\d+)"', part)]
        ind = re.search(r'<w:tblInd w:w="(-?\d+)"', part)
        print(f"\nTABLE grid mm {grid} total {round(sum(grid), 1)} indent {tw(ind[1]) if ind else 0}")
        for row in re.findall(r"<w:tr[ >].*?</w:tr>", part, re.S):
            h = re.search(r'<w:trHeight(?: w:hRule="(\w+)")? w:val="(\d+)"', row)
            cells = ["".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", c))
                     for c in re.findall(r"<w:tc>.*?</w:tc>", row, re.S)]
            print(f"  row h={tw(h[2]) if h else 'auto'}mm {h[1] if h and h[1] else ''} {cells}")
        borders = set(re.findall(r'<w:(top|left|bottom|right|insideH|insideV) w:val="(\w+)" w:sz="(\d+)"', part))
        print("  borders (sz in 1/8 pt):", sorted(borders))
        continue
    for p in re.findall(r"<w:p[ >].*?</w:p>", part, re.S):
        text = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p))
        jc = re.search(r'<w:jc w:val="(\w+)"', p)
        ind = re.search(r"<w:ind ([^>]*)/>", p)
        sz = sorted(set(int(s) / 2 for s in re.findall(r'<w:sz w:val="(\d+)"', p)))
        bold = re.search(r'<w:b(?: w:val="(?:1|true|on)")?\s*/>', p)
        flags = (["bold"] if bold else []) + (["underline"] if "<w:u " in p else [])
        indent = {k: tw(v) for k, v in re.findall(r'w:(\w+)="(-?\d+)"', ind[1])} if ind else {}
        print(f"P {jc[1] if jc else 'left'} indent={indent} size={sz or 'default'} {flags} | {text!r}")

for part in ("header", "footer"):
    for name in z.namelist():
        if re.match(rf"word/{part}\d+\.xml$", name):
            xml = z.read(name).decode("utf-8")
            rels_name = name.replace("word/", "word/_rels/") + ".rels"
            rels = z.read(rels_name).decode("utf-8") if rels_name in z.namelist() else ""
            for cx, cy in re.findall(r'<wp:extent cx="(\d+)" cy="(\d+)"', xml):
                print(f"\n{part} picture {round(int(cx) * EMU, 1)} x {round(int(cy) * EMU, 1)} mm,",
                      "targets:", re.findall(r'Target="(media/[^"]+)"', rels))
