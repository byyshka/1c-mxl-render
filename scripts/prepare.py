"""Lint a Template.xml and write the job the helper will run.

Usage: python -I prepare.py <Template.xml> <job.json> <job-out.json> [<job dir>]

Prints WARN lines for layout defects that a render does not show clearly:
  - a row-level format with a border (DSL "rowStyle" with a border): every cell of the row is framed,
    including columns past the layout, so the 1C window shows an endless grid to the right;
  - a drawing with zero width or height (both anchors on the same row or column, zero offsets);
  - an area and a drawing with the same name (GetArea then fails).
Prints INFO dup-param for a parameter placed in several cells of one area (every cell prints the same value) and
INFO empty-template for a template-text cell output with all its parameters empty (its static text prints alone).
Prints NOTE unknown-param for a job parameter the area does not have (printed nowhere) and drops it.
Expands "probe"/"probes" into extra rows, resolves "drawings" paths against the job folder and prints the width
of the layout actually used (columns up to the last filled or merged one). Page orientation and margins are not
read here: the helper takes them from the template itself, as the platform reads it, unless the job sets them.
"""
import ast
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")  # job errors name areas in Cyrillic; a pipe got the ANSI code page
NS ={"d": "http://v8.1c.ru/8.2/data/spreadsheet", "v8": "http://v8.1c.ru/8.1/data/core"}
BORDER_TAGS = ("border", "leftBorder", "topBorder", "rightBorder", "bottomBorder")

template, job_in, job_out = sys.argv[1:4]
root = ET.parse(template).getroot()
formats = root.findall("d:format", NS)


def has_border(index):
    if index < 1 or index > len(formats):
        return False
    return any(formats[index - 1].find(f"d:{tag}", NS) is not None for tag in BORDER_TAGS)


areas = []
for item in root.findall("d:namedItem", NS):
    area = item.find("d:area", NS)
    if area is not None and area.findtext("d:type", namespaces=NS) == "Rows":
        areas.append((int(area.findtext("d:beginRow", namespaces=NS)), int(area.findtext("d:endRow", namespaces=NS)),
                      item.findtext("d:name", namespaces=NS)))


def area_of(row):
    return next((name for begin, end, name in areas if begin <= row <= end), "-")


warnings = 0
leaking = []
for item in root.findall("d:rowsItem", NS):
    fmt = item.findtext("d:row/d:formatIndex", namespaces=NS)
    if fmt and has_border(int(fmt)):
        row = int(item.findtext("d:index", namespaces=NS))
        leaking.append(f"{row + 1} ({area_of(row)})")
if leaking:
    warnings += 1
    print(f"WARN row-border: rows {', '.join(leaking)} carry a border in the ROW format. In the 1C window "
          "every cell to the right of the layout gets a frame (endless grid); the PDF hides it behind the "
          "print area. Put the border on the cells (cell style), not on the row (rowStyle).")

area_names = {item.findtext("d:name", namespaces=NS) for item in root.findall("d:namedItem", NS)
              if item.find("d:area", NS) is not None}
drawing_names = {item.findtext("d:name", namespaces=NS) for item in root.findall("d:namedItem", NS)
                 if item.find("d:drawingID", NS) is not None}
for name in sorted(area_names & drawing_names):
    warnings += 1
    print(f"WARN name-clash: area and drawing are both named {name!r}; GetArea/ПолучитьОбласть(\"{name}\") "
          "then fails with \"area not found\". Rename one of them.")

for drawing in root.findall("d:drawing", NS):
    get = lambda tag: int(drawing.findtext(f"d:{tag}", default="0", namespaces=NS))
    flat_rows = get("beginRow") == get("endRow") and get("beginRowOffset") == get("endRowOffset")
    flat_cols = get("beginColumn") == get("endColumn") and get("beginColumnOffset") == get("endColumnOffset")
    if flat_rows or flat_cols:
        warnings += 1
        side = "height" if flat_rows else "width"
        print(f"WARN drawing-size: drawing id {drawing.findtext('d:id', namespaces=NS)} has zero {side}: "
              "end the picture at the start of the next row / the column after the last one.")

# A parameter in several cells of one area prints the same value in each. Vendor templates do it on purpose
# at times, so it is INFO, not WARN; on M-11 it made "issued" repeat "requested" in two columns.
cells_of = {}
for item in root.findall("d:rowsItem", NS):
    row, index = int(item.findtext("d:index", namespaces=NS)), -1
    for cell in item.findall("d:row/d:c", NS):
        explicit = cell.findtext("d:i", namespaces=NS)
        index = int(explicit) if explicit else index + 1
        name = cell.findtext("d:c/d:parameter", namespaces=NS)
        if name and area_of(row) != "-":
            cells_of.setdefault((area_of(row), name), []).append(f"row {row + 1} col {index + 1}")
for (area, name), places in cells_of.items():
    if len(places) > 1:
        print(f"INFO dup-param: area {area}: {name} in {len(places)} cells ({', '.join(places)}) - each prints the "
              "same value; if the printed form needs different values there, the module fills them by code or "
              "the template is wrong.")

job = json.load(open(job_in, encoding="utf-8-sig"))
job_dir = sys.argv[4] if len(sys.argv) > 4 else os.path.dirname(os.path.abspath(job_in))

# A template cell ("№ [Номер] от [Дата] г.") whose parameters are all empty still prints its static text: on a
# real form the "no rows" line printed "Расходный ордер на товары № от г.". Nothing is clipped, so only this says.
template_cells = []
row_params = {}  # row -> every parameter the row holds: parameter cells and names inside template text
for item in root.findall("d:rowsItem", NS):
    row, index = int(item.findtext("d:index", namespaces=NS)), -1
    for cell in item.findall("d:row/d:c", NS):
        explicit = cell.findtext("d:i", namespaces=NS)
        index = int(explicit) if explicit else index + 1
        name = cell.findtext("d:c/d:parameter", namespaces=NS)
        if name:
            row_params.setdefault(row, set()).add(name)
        fmt = cell.findtext("d:c/d:f", namespaces=NS)
        if not fmt or not 1 <= int(fmt) <= len(formats) or \
                formats[int(fmt) - 1].findtext("d:fillType", namespaces=NS) != "Template":
            continue
        text = " ".join(t.text or "" for t in cell.findall("d:c/d:tl/v8:item/v8:content", NS))
        names = re.findall(r"\[([^\]]+)\]", text)
        row_params.setdefault(row, set()).update(names)
        if names and re.sub(r"\[[^\]]+\]", "", text).strip() and area_of(row) != "-":
            template_cells.append((area_of(row), row, index, text, names))

# A parameter the area does not have is printed nowhere (Параметры.Заполнить skips it): a typo in the job, or
# another area's parameter. It is dropped here, so check.py does not report it as CLIPPED.
drawing_params = {p.text for p in root.iterfind("d:drawing//d:parameter", NS)}
rows_of = {name: range(begin, end + 1) for begin, end, name in areas}
unknown = {}
for output in job.get("outputs", []):
    if output.get("area") not in rows_of or not output.get("params"):
        continue
    known = set().union(*(row_params.get(r, set()) for r in rows_of[output["area"]])) | drawing_params
    for name in [n for n in output["params"] if n not in known]:
        del output["params"][name]
        names = unknown.setdefault(output["area"], [])
        if name not in names:
            names.append(name)
for area, names in unknown.items():
    print(f"NOTE unknown-param: area {area} has no parameter {', '.join(names)}: printed nowhere (a typo, or "
          "another area's parameter); left out of the clip check.")
reported = set()
for output in job.get("outputs", []):
    params = output.get("params") or {}
    for area, row, index, text, names in template_cells:
        if area == output.get("area") and (row, index) not in reported and \
                not any(str(params.get(n, "")).strip() for n in names):
            reported.add((row, index))
            print(f"INFO empty-template: area {area} row {row + 1} col {index + 1}: all parameters of the template "
                  f"text {text!r} are empty, the static text prints alone. If the form prints this area for an "
                  "empty line, give that case its own area or set the cell text in code.")

for output in job.get("outputs", []):
    drawings = output.get("drawings") or {}
    for name, path in drawings.items():
        drawings[name] = os.path.normpath(os.path.join(job_dir, path))
        if not os.path.exists(drawings[name]):
            raise SystemExit(f"drawings: file not found for {name!r}: {drawings[name]}")

# Probe rows: the same area repeated with one text parameter at every length of a range, as typed and in
# capitals (capitals are wider and wrap earlier). A row-height rule that fails between two line counts
# shows up as CLIPPED on exactly those lengths. "probe" is one probe, "probes" a list of them.
PHRASE = "Бумага офисная для лазерных принтеров белая матовая 210x297 А4 80 г/м2 для двусторонней"
FUNCTIONS = {"ceil": math.ceil, "floor": math.floor, "min": min, "max": max}
OPERATORS = {ast.Add: lambda a, b: a + b, ast.Sub: lambda a, b: a - b, ast.Mult: lambda a, b: a * b,
             ast.Div: lambda a, b: a / b, ast.FloorDiv: lambda a, b: a // b, ast.Mod: lambda a, b: a % b}


def height_rule(rule, n):
    """The module's row-height formula: numbers, n, + - * / // %, unary minus, ceil/floor/min/max. Nothing else
    is evaluated, so a job file cannot run code (it went through eval before)."""
    def value(node):
        if isinstance(node, ast.Expression):
            return value(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id == "n":
            return n
        if isinstance(node, ast.BinOp) and type(node.op) in OPERATORS:
            return OPERATORS[type(node.op)](value(node.left), value(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -value(node.operand) if isinstance(node.op, ast.USub) else value(node.operand)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS \
                and not node.keywords:
            return FUNCTIONS[node.func.id](*[value(a) for a in node.args])
        raise SystemExit(f"probe rowHeight {rule!r}: only numbers, n, + - * / // %, ceil, floor, min, max are allowed")
    if type(rule) in (int, float):  # a fixed height, written as on a normal output
        return rule
    try:
        return value(ast.parse(str(rule), mode="eval"))
    except SyntaxError:
        raise SystemExit(f"probe rowHeight {rule!r}: not an arithmetic expression")
    except (ArithmeticError, TypeError, ValueError) as error:
        raise SystemExit(f"probe rowHeight {rule!r} at n={n}: {error}")


# Probe rows go after the form, from a sheet of their own: inserted after the last line they pushed the footer
# to a later sheet and split it there (a false CLIPPED on a UPD footer), and changed the form's own pagination.
probes = job.pop("probes", []) + ([job.pop("probe")] if "probe" in job else [])
outputs = job["outputs"]
probe_rows = []
for probe in probes:
    positions = [i for i, o in enumerate(outputs) if o.get("area") == probe["area"] and not o.get("probe")]
    if not positions:
        raise SystemExit(f"probe: area {probe['area']!r} is not in outputs")
    source = outputs[positions[0]]
    param = probe["param"]
    if param not in (source.get("params") or {}):
        raise SystemExit(f"probe: {param!r} is not among the parameters of the first {probe['area']!r} output")
    words = str(source["params"][param]).split()
    if len(words) < 3:  # a one-word placeholder wraps by letters, not by words: use a real-looking phrase
        words = PHRASE.split()
    rule = probe.get("rowHeight")
    rows = []
    for length in range(probe.get("from", 30), probe.get("to", 150) + 1, probe.get("step", 3)):
        text = ""
        while len(text) < length:
            text += words[len(text.split()) % len(words)] + " "
        text = text[:length].rstrip()
        text += "x" * (length - len(text))
        for upper in (False, True):
            value = text.upper() if upper else text
            row = {"area": probe["area"], "params": dict(source.get("params") or {}, **{param: value}),
                   "probe": f"{param} {length} chars{' UPPER' if upper else ''}", "probeParam": param}
            if rule:
                row["rowHeight"] = height_rule(rule, length)
            rows.append(row)
    probe_rows += rows
    print(f"probe: {len(rows)} rows of {probe['area']!r}, {param} from {probe.get('from', 30)} to "
          f"{probe.get('to', 150)} chars{f', rowHeight = {rule}' if rule else ', template row height'}, "
          "after the form from a new sheet")
if probe_rows:
    job["outputs"] = outputs + [{"pageBreak": True}] + probe_rows

json.dump(job, open(job_out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
print(f"lint: {warnings} warning(s)")


# Width of the layout actually used: per column set, columns up to the last one a cell or a merge touches.
# Trailing columns of default width that hold nothing do not count (they made the figure 20 mm too wide).
def width_units(index):
    if not index or int(index) < 1 or int(index) > len(formats):
        return 0
    return int(formats[int(index) - 1].findtext("d:width", default="0", namespaces=NS) or 0)


default_width = width_units(root.findtext("d:defaultFormatIndex", default="0", namespaces=NS))
used, row_set = {}, {}
for item in root.findall("d:rowsItem", NS):
    set_id = item.findtext("d:row/d:columnsID", default="", namespaces=NS)
    row_set[int(item.findtext("d:index", namespaces=NS))] = set_id
    index = -1
    for cell in item.findall("d:row/d:c", NS):
        explicit = cell.findtext("d:i", namespaces=NS)
        index = int(explicit) if explicit else index + 1
        used[set_id] = max(used.get(set_id, -1), index)
for merge in root.findall("d:merge", NS):
    # A merge without its own columnsID belongs to the column set of its row.
    set_id = merge.findtext("d:columnsID", namespaces=NS) or \
        row_set.get(int(merge.findtext("d:r", default="-1", namespaces=NS)), "")
    last = int(merge.findtext("d:c", default="0", namespaces=NS)) + int(merge.findtext("d:w", default="0", namespaces=NS))
    used[set_id] = max(used.get(set_id, -1), last)
widths = []
for columns in root.findall("d:columns", NS):
    set_id = columns.findtext("d:id", default="", namespaces=NS)
    if set_id not in used:
        continue
    explicit = {int(c.findtext("d:index", namespaces=NS)): width_units(c.findtext("d:column/d:formatIndex", namespaces=NS))
                for c in columns.findall("d:columnsItem", NS)}
    widths.append(sum(explicit.get(k, default_width) for k in range(used[set_id] + 1)) * 0.2315)
if widths:
    print(f"layout-width-mm={max(widths):.1f}")
