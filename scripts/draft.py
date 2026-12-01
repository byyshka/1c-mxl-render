"""Write a draft job.json from a template: every row area in page order, every parameter filled.

Usage: python -I draft.py <Template.xml> <job.json> [--rows N] [--line <area>] [--probe-param <parameter>]
                          [--module <ObjectModule.bsl>]

The draft renders as is, so the first look at an unknown template costs one command. It is a starting point,
not the print module: alternative areas (a table header with and without discount, line variants) all come
out one under another, and the orientation is a guess when the template does not store it.

- A date, a code or number, a rate and an amount get a value of that kind (by the parameter name); any other
  parameter gets its own name, so the picture shows which parameter sits where. Template parameters
  ("[Номер]" inside a text cell) are filled the same way.
- The script does not understand the form: it outputs the template's named row areas top to bottom, each once.
  The only guess is the line area: named "Строка", else the "Строка…" area with most parameters; it is
  repeated N times (3). A form whose lines are named otherwise gets no line area ("line area -" in the
  summary): name it with --line, and the probed column with --probe-param.
- A probe is added for its text column: a parameter whose name contains Представление / Номенклатур / Товар /
  Наименование, a wrapping cell first; else the first one that is not a code, number, date or amount, taking a
  parameter cell with wrap before other cells and before parameters inside template text.
- The job's folder is created when missing.
- --module: a parameter whose name the print module never mentions is left empty and listed in the summary.
  A name built in code ("Итого" + Ключ + "НаСтранице") counts as mentioned. When the module fills areas from
  data (Параметры.Заполнить(Выборка)), unnamed parameters may come from query fields elsewhere: they are
  listed but kept filled (a TORG-12 draft otherwise emptied 10 parameters the module sets).
- Column areas are listed in "_columnAreas": output them yourself with "join" where the module does.
"""
import json
import os
import re
import sys
import xml.etree.ElementTree as ET

sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")
NS = {"d": "http://v8.1c.ru/8.2/data/spreadsheet", "v8": "http://v8.1c.ru/8.1/data/core"}

template, job_out = sys.argv[1], sys.argv[2]
def option(name, default=None):
    return sys.argv[sys.argv.index(name) + 1] if name in sys.argv else default


rows_per_line = int(option("--rows", 3))
line_name, probe_name = option("--line"), option("--probe-param")
module_path = option("--module")
module_text = open(module_path, encoding="utf-8-sig").read() if module_path else None
unused = []  # parameters the print module never mentions: likely printed empty
kept = []  # never mentioned, but in an area the module fills from data: may be set from there
root = ET.parse(template).getroot()
formats = root.findall("d:format", NS)


def format_text(index, tag):
    if not index or int(index) < 1 or int(index) > len(formats):
        return ""
    return formats[int(index) - 1].findtext(f"d:{tag}", default="", namespaces=NS)


# Parameters by row index, in reading order. Parameters inside template text ("№ [Номер] от [Дата]") and those
# of wrapping cells are remembered apart: the probe wants a wrapping text column, not a date in a template.
params_by_row, in_template, wrapping = {}, set(), set()
for item in root.findall("d:rowsItem", NS):
    row = int(item.findtext("d:index", namespaces=NS))
    names = []
    for cell in item.findall("d:row/d:c/d:c", NS):
        fmt = cell.findtext("d:f", namespaces=NS)
        name = cell.findtext("d:parameter", namespaces=NS)
        if name:
            names.append(name)
            if format_text(fmt, "textPlacement") == "Wrap":
                wrapping.add(name)
        if format_text(fmt, "fillType") == "Template":
            for text in cell.findall("d:tl/v8:item/v8:content", NS):
                found = re.findall(r"\[([^\]]+)\]", text.text or "")
                names += found
                in_template.update(found)
    params_by_row[row] = names

row_areas, column_areas = [], []
for item in root.findall("d:namedItem", NS):
    area = item.find("d:area", NS)
    if area is None:
        continue
    kind, name = area.findtext("d:type", namespaces=NS), item.findtext("d:name", namespaces=NS)
    if kind == "Rows":
        begin, end = int(area.findtext("d:beginRow", namespaces=NS)), int(area.findtext("d:endRow", namespaces=NS))
        names = []
        for row in range(begin, end + 1):
            names += [n for n in params_by_row.get(row, []) if n not in names]
        row_areas.append((begin, name, names))
    else:
        column_areas.append(name)
row_areas.sort()

if line_name:
    lines = [a for a in row_areas if a[1] == line_name]
    if not lines:
        raise SystemExit(f"--line {line_name!r}: no such row area; areas: {', '.join(a[1] for a in row_areas)}")
else:
    lines = [a for a in row_areas if a[1] == "Строка"] or \
        sorted([a for a in row_areas if a[1].startswith("Строка")], key=lambda a: -len(a[2]))
line = lines[0] if lines else None

PLACEHOLDERS = (  # first match wins: a value of the kind the parameter holds, so narrow columns are fair
    (("Дата",), "20.11.2026"),
    (("ИНН", "КПП", "ОКПО", "ОКДП", "ОКЕИ", "ОКУД", "БИК", "Код", "Счет", "Номер"), "1234567890"),
    (("Ставка",), "20%"),
    (("ЕдиницаИзмерения", "Упаковк"), "шт"),
    (("Статус",), "1"),
    (("Количество", "Масса", "Мест"), "15"),
    (("Сумма", "Цена", "Итого", "Всего", "Скидка", "Акциз", "НДС"), "12 345,67"),
)


def named_in_module(name):
    if re.search(r"(?<![\w])" + re.escape(name) + r"(?![\w])", module_text):
        return True
    # A name built in code: "Итого" + Ключ + "НаСтранице" names ИтогоКоличествоНаСтранице.
    starts = re.findall(r'"(\w{3,})"\s*\+', module_text)
    ends = re.findall(r'\+\s*"(\w{3,})"', module_text)
    return any(name.startswith(s) for s in starts) or any(name.endswith(e) and name != e for e in ends)


# A module that fills an area from data (Параметры.Заполнить(Выборка)) sets parameters it never names: their
# names come from query fields, often in the document manager. Then nothing is emptied, unnamed parameters are
# only listed. Tracing which area a variable holds failed: modules reuse one variable name for several areas
# (on TORG-12 a per-area rule emptied four line parameters the module fills); a wrongly empty cell looks like a
# defect, a wrongly filled one is visible and listed.
fills_from_data = module_text is not None and bool(
    re.search(r"\.Параметры\.Заполнить\(\s*(?!Новый\b)\w", module_text))


def placeholder(name, number, area):
    if module_text is not None and not named_in_module(name):
        if fills_from_data:
            if name not in kept:
                kept.append(name)
        else:
            if name not in unused:
                unused.append(name)
            return ""
    if "НомерСтроки" in name:
        return number
    for keys, value in PLACEHOLDERS:
        # Case-sensitive, so a key matches a word of the CamelCase name: "Код" not in "Штрихкод", "Мест" not in
        # "Вместимость".
        if any(key in name for key in keys):
            return value
    return name


outputs = []
for _, name, names in row_areas:
    repeat = rows_per_line if line and name == line[1] else 1
    for number in range(1, repeat + 1):
        output = {"area": name}
        if names:
            output["params"] = {n: placeholder(n, number, name) for n in names}
        outputs.append(output)

filled = ("Parameters the module never mentions are left empty (--module, by name only), unless the module fills "
          "areas from data (Параметры.Заполнить): then they stay filled, as they may be set from there; the summary "
          "lists them either way."
          if module_text is not None else
          "Every parameter is filled here, but the print module may leave some empty: pass --module or check it "
          "before taking the picture as complete.")
job = {"_note": "Draft from draft.py: every row area once, the line area repeated. Remove alternative areas "
                "the module does not print together, set real values where it matters. " + filled +
                " Add {\"pageBreak\": true} where the module calls ВывестиГоризонтальныйРазделительСтраниц, "
                "\"breakIfNoFit\" where it calls ПроверитьВывод.",
       "outputs": outputs}
if column_areas:
    job["_columnAreas"] = column_areas

if line and line[2]:
    numeric = ("Код", "Номер", "Артикул", "Количество", "Сумма", "Цена", "Ставка", "Единица", "Дата")
    texts = [n for n in line[2] if not any(k in n for k in numeric)] or line[2]
    # Own cells before template text, wrapping cells first (on a real form ДатаРО from "№ [НомерРО] от [ДатаРО]"
    # was probed instead of the wrapping СкладРО).
    texts = sorted(texts, key=lambda n: (n in in_template, n not in wrapping))
    keys = ("Представление", "Номенклатур", "Товар", "Наименование")
    # A wrapping cell wins over the name keys: a one-line Представление next to a wrapping Наименование is not
    # where long text breaks.
    wrapped = [n for n in texts if n in wrapping and n not in in_template]
    text_param = probe_name or next((n for group in (wrapped, texts) for k in keys for n in group if k in n),
                                    texts[0])
    if text_param not in line[2]:
        raise SystemExit(f"--probe-param {text_param!r} is not a parameter of {line[1]}: {', '.join(line[2])}")
    job["probe"] = {"area": line[1], "param": text_param, "from": 20, "to": 160, "step": 7}
    # A fixed template height clips long text unless the module raises it: say so before the probe does.
    fixed = []
    for item in root.findall("d:rowsItem", NS):
        if int(item.findtext("d:index", namespaces=NS)) == line[0]:
            fmt = item.findtext("d:row/d:formatIndex", namespaces=NS)
            height = formats[int(fmt) - 1].findtext("d:height", default="0", namespaces=NS) if fmt else "0"
            if int(height) > 0:  # 0 means auto height: the row grows with wrapped text
                fixed.append(height)
    if fixed:
        job["_probeNote"] = (f"row {line[1]} has a fixed height in the template; if the print module sets "
                             "ВысотаСтроки, put its formula into probe.rowHeight, otherwise long text is clipped")

# Orientation: only the template's own setting is reliable (prepare.py reads it). Width does not tell it:
# vendor portrait forms are wider than the page and print shrunk, so a guess was wrong on an ERP act.
settings = root.find("d:printSettings", NS)
orientation_known = settings is not None and bool(settings.findtext("d:pageOrientation", namespaces=NS))
if not orientation_known:
    job["_orientation"] = "not stored in the template: set \"orientation\" the way the print module does"

os.makedirs(os.path.dirname(os.path.abspath(job_out)), exist_ok=True)
json.dump(job, open(job_out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"draft: {len(row_areas)} row areas, {sum(len(a[2]) for a in row_areas)} parameters, "
      f"line area {line[1] if line else '-'} x{rows_per_line if line else 0}, "
      f"probe {job.get('probe', {}).get('param', '-')}, "
      f"orientation {'from template' if orientation_known else 'NOT in template - set it as the module does'}; "
      + (f"not in the module: {', '.join(unused)} (left empty); " if unused else "")
      + (f"not named in the module: {', '.join(kept)} (kept filled: the module fills areas with "
         "Параметры.Заполнить from data, they may come from there - check which are really set); " if kept else "")
      + ("parameters checked against the module by name only, " if module_text is not None
         else "all parameters filled - the module may leave some empty (pass --module), ")
      + "page breaks are not in the draft"
      f"{', column areas: ' + ', '.join(column_areas) if column_areas else ''}")
