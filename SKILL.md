---
name: mxl-render
description: "See a 1C print form layout (MXL Template.xml) the way it prints, without a client or working infobase: a throwaway file infobase with a tiny service configuration outputs the template areas with sample parameters to PDF and PNG, reports clipped text, row borders that leak to the right, zero-size pictures and name clashes, probes text lengths around line breaks; measure the result in millimetres and copy exact geometry from a docx blank. Use after every layout edit instead of guessing, and when a print form must match a Word/paper original. Триггеры: отрисуй макет, рендер макета, снимок печатной формы, посмотреть как печатается, проверь вёрстку, макет как в ворде, сверить с бланком, печатная форма кривая, MXL в PDF, MXL в картинку, размеры из docx."
metadata:
  tags: [1c, mxl, print-form, layout, render, docx]
---

# mxl-render — look at a print form before the user does

> **Status: in testing.** If something did not work, the output said something that turned out wrong, or
> something was unclear or missing, tell the user and suggest reporting it as an issue or a pull request in the
> `1c-mxl-render` repository on GitHub (with the command and the output line).

A layout compiled by `1c-mxl-compile` and passed by `1c-mxl-validate` (`mxl-compile` / `mxl-validate` in
[cc-1c-skills](https://github.com/Nikolay-Shirokov/cc-1c-skills), MIT; any other way to get a Template.xml works
too) can still print wrong: clipped rows,
zero-size pictures, a table wider than the page, a grid of empty framed cells in the 1C window. Only a render
shows it. This skill renders a Template.xml in about 12-25 seconds (measured: a fresh cache 16 s, a repeat 12-14 s, a job
with 42 probe rows 26 s; the script prints `render took N s`) on a file infobase it creates itself
(`%LOCALAPPDATA%\mxl-render`), so no client base, toolkit or loaded processor is involved, and it runs
unattended — no dialog to click.

How: the infobase holds a tiny service configuration (`helper/cf`): the template under test is loaded as its
common template `Layout`, the managed application module reads the job path from `/C`, a server common
module outputs the areas and writes the files, the session closes itself. The render code lives in the
configuration on purpose: an external processor run with `/Execute` stops on the platform's unsafe-action
warning for every new build, and the `/DisableUnsafeActionProtection` key suggested in some agent kits is
ignored by 8.3.27 (checked: the dialog still appears).

Scripts: the `scripts` folder next to this SKILL.md (below: `<scripts>`). Needs 1C:Enterprise 8.3.24 or later installed locally (found under Program Files; otherwise pass `-V8Path <1cv8.exe>`), PowerShell 7 and a Python with `pymupdf` installed without `--user` (the scripts run with `-I`): `render.ps1` finds one itself (PATH, then the per-user and the all-users installs; or pass `-Python <python.exe>`) and prints it as `python: <path>` — run `measure.py` with that interpreter.

## Workflow

1. **Original first.** If the form must look like a Word blank, dump its geometry:
   `python -I <scripts>\docx-dims.py <blank.docx>` — page and margins, default font, every paragraph
   (alignment, indent, size, bold/underline), every table (grid columns in mm, row heights, borders),
   header/footer pictures with their size in mm. Pictures: `python -I -m zipfile -e <blank.docx> <dir>`
   (`word/media/`). Design the layout from these numbers, not from a screenshot.
2. **Build the layout** with the layout compiler (`1c-mxl-compile` / `mxl-compile`, see above), converting mm with
   the factors below.
3. **Write a job** — start from a draft: `python -I <scripts>\draft.py <Template.xml> <job.json>` lists every
   named row area top to bottom with every parameter filled (dates, codes, amounts get values of that kind,
   the rest their own name, so the picture shows which parameter is where), repeats the line area 3 times and
   adds a probe for its text column. It does not understand the form: the line area is the one named
   `Строка` (or the `Строка…` area with most parameters); a form named otherwise gets `line area -` — pass
   `--line <area>` and `--probe-param <parameter>`. Then edit the draft: remove alternative areas the module
   never prints together, set `orientation` when the summary says it is not in the template, put the
   module's height formula into `probe.rowHeight` when the draft notes a fixed line height, add
   `{"pageBreak": true}` where the module calls `ВывестиГоризонтальныйРазделительСтраниц` and `breakIfNoFit` on
   every output the module checks with `ПроверитьВывод` (never pick rows per sheet by hand), drop parameters the
   module never fills, use real data. Pass `--module <ObjectModule.bsl>` to the draft: parameters whose names
   the module never mentions are left empty and listed (by name only; a name built as `"Итого" + Ключ` counts
   as mentioned). If the module fills areas from data (`Параметры.Заполнить(Выборка)`), they stay filled and are
   listed as `not named in the module`: their values may come from query fields outside the module, so check
   which of them are really set before calling an empty field a defect.
4. **Render:**
   ```powershell
   pwsh -NoProfile -File "<scripts>\render.ps1" -Template <Template.xml> -Job <job.json> -Out <dir>
   ```
   To keep a run apart from other runs (its own service infobase and logs), add `-CacheDir <folder>`; never
   redirect `LOCALAPPDATA` for that — 1C keeps its own user files there, and a run then hangs on a dialog
   about access to `C:\`. The cache folder must be the tool's own: its `cf` subfolder is replaced on every run
   (a `cf` that is not the tool's, such as a configuration dump, stops the run and is left alone).
   One render at a time per cache folder (one file infobase); parallel runs need separate `-CacheDir`.
   1C runs with hidden windows. A run that hits a 1C dialog (licence, lock) waits for the timeout and then says
   so: rerun with `-ShowWindows` to see the dialog. When the template and the service configuration are the
   same as at the last load, the load is skipped (`configuration unchanged since the last load`).
   Output in `<dir>`: `auto_N.png` / `auto.pdf` (fit to page — what the user usually prints),
   `s100_N.png` / `s100.pdf` (100 % scale, for measuring), `doc.mxl`, `info.txt` (margins, page counts taken
   from the PDF files; the platform's own count, which can be one short, follows in brackets), `job.run.json`
   (the job as the helper ran it, probes expanded). Other files in `<dir>`, a `job.json` too, are not touched.
   On a BSL error the script prints `error.txt` and stops; a template the platform cannot load fails at the
   configuration load (`load.log` in the cache folder, `%LOCALAPPDATA%\mxl-render` by default).
   Orientation and margins: unless the job sets them, the helper takes them from the template as the platform
   reads it (`info.txt`: `template_margins_mm`, `template_orientation`). Give them in the job when the print module
   sets them in code (TORG-12 and the like set landscape in code). In Template.xml margins are stored in hundredths
   of a millimetre (`<leftMargin>1000</leftMargin>` is 10 mm).
   **Read the script output before the picture. Every WARN and CLIPPED line is a defect to fix:**
   - `WARN row-border` — a border sits in the row format: in the 1C window the grid runs on to the right
     forever; the PDF hides it behind the print area, the user sees it every time. Move the border to cells.
   - `WARN drawing-size` — a picture with zero width or height.
   - `WARN name-clash` — an area and a drawing share a name; `ПолучитьОбласть` then fails with
     "area not found". Rename one.
   - `INFO dup-param` — one parameter sits in several cells of an area, so each cell prints the same value.
     Vendor templates do it on purpose at times; when the columns mean different things (M-11: requested and
     issued), the printed form shows one number twice. Read the module before calling it a defect.
   - `INFO empty-template` — a template-text cell («№ [Номер] от [Дата] г.») is output with all its parameters
     empty, so its static text prints alone («№ от г.»). Typical for the "no rows → one empty line" case of a
     print form: give that case its own area or set the cell text in the module.
   - `NOTE unknown-param` — the job gives a parameter the area does not have: it prints nowhere (a typo, or
     another area's parameter). It is left out of the clip check; fix the job.
   - `NOTE probe-copy` — another parameter copied into probe rows is cut in some copies (a tall area split
     between sheets, for one). Not counted as CLIPPED: the probe does not test it, the render without probes does.
   - `CLIPPED: …` — that value is not whole on the page as many times as the job prints it. A cut cell never
     holds its whole value in the PDF text: wrapped lines below the row height are not output, and text cut by
     the column width is output as the visible fragment only. Raise the row height (or its formula in the
     module), or widen the column. Not checked: values shorter than 3 characters and JSON numbers (1C prints
     numbers in its own format) — give amounts and quantities as strings (`"12 345,67"`) to have them checked.
   - `INFO scale` — at 100 % the form needs more pages than fitted, so it prints shrunk. Normal for vendor
     forms (TORG-12, UPD, acts are all built wider than the page); a defect only when the form must keep real
     sizes, as with a Word or paper blank. Judge it by the line `layout: widest column set X mm, printable
     width Y mm (sheet W mm, margins …) - wider by Z mm` (columns actually in use against the sheet width of
     s100.pdf minus margins).
5. **Look** at `auto_1.png` with Read. **Measure** when it must match an original:
   `python -I <scripts>\measure.py <dir>/s100.pdf` — the sheet size, then for every sheet x of every vertical
   line, y of every horizontal line, every text span with position and font size, all in mm. A form wider than
   the printable area is split into several sheets at 100 %: its right part is on the next sheet. Give a sheet
   number to read one.
   `--crop <y0_mm> <y1_mm> <out.png>` zooms into a strip (200 dpi) to check borders and clipping; with a crop
   only the strip is saved, run again without it to measure. A span longer than 60 characters is shortened and
   marked `… (N chars)`.
   `measure.py` reads any PDF, not only a render: when the original is a PDF (a sample exported from Excel or
   Word), measure it first and take column widths and font sizes from it before compiling the layout; then
   measure the render and compare.
6. Fix, recompile, render again until there is no WARN and no CLIPPED. Show the user the PNG next to the
   original.

**MCP tools.** If the MCP server `mxl-render` is connected (`mcp_server/mxl_render_mcp.py`), its tools `render`,
`draft` and `measure` run exactly these scripts with the same arguments (absolute paths only) and return the same
output (without the `python:` line: use the `measure` tool) plus the paths of the files this run wrote; use them
instead of the shell. Everything below applies unchanged.

## Job format (`job.json`, UTF-8)

```json
{
  "orientation": "Portrait",
  "margins": {"left": 15, "right": 15, "top": 10, "bottom": 10},
  "outputs": [
    {"area": "Шапка", "drawings": {"Логотип": "logo.png"}},
    {"area": "Строка", "params": {"НомерСтроки": 1, "Номенклатура": "Сверло 6 мм", "Количество": "5"}},
    {"area": "Строка", "params": {"НомерСтроки": 2, "Номенклатура": "Очень длинное наименование ..."}, "rowHeight": 32},
    {"area": "Строка|Колонка", "join": true, "params": {"Значение": "..."}},
    {"pageBreak": true},
    {"area": "Подвал"}
  ],
  "probes": [
    {"area": "Строка", "param": "Номенклатура", "from": 30, "to": 150, "step": 3, "rowHeight": "16 * ceil(n / 70)"},
    {"area": "Подвал", "param": "СуммаПрописью", "from": 40, "to": 160, "step": 10}
  ]
}
```

- `orientation` — `Portrait` or `Landscape` (any other value fails the render); `margins` in mm; `printer`.
- `area` — a named area (`ПолучитьОбласть`), including an intersection `"Строка|Колонка"`.
- `params` — filled with `Параметры.Заполнить`.
- `drawings` — pictures put into named drawings of the area (`Область.Рисунки.<Имя>.Картинка`), the way print
  forms show a logo, a stamp or a facsimile. Paths are relative to the job file. A picture put into a cell
  parameter prints as the word «Картинка», so the skill does not offer that. An unknown drawing name fails.
- `join` — `Присоединить` instead of `Вывести`: places the area to the right of the last one. Works with column
  areas and intersections; a row area joined to a row area goes below, not beside.
- `rowHeight` — row height in points set on the output range, a mirror of what the print module does.
- `{"pageBreak": true}` — an output of its own: `ВывестиГоризонтальныйРазделительСтраниц`, as print modules do
  between a title page, the table and the signatures.
- `breakIfNoFit` — the module's page logic: before this output `ПроверитьВывод` checks that the area (with the
  areas in `with`) fits on the current sheet; if not, a page break is put and the areas in `repeat` (a table
  header) are output first. `{"with": ["Итого", "Подвал"], "repeat": ["ШапкаТаблицы"]}`, or `true`. Put it on
  every line output instead of guessing rows per sheet. `ПроверитьВывод` needs a printer installed; the helper
  sets the document's printer to `Microsoft Print to PDF` (a remote desktop's redirected default printer
  paginated one sheet less than the PDF). Another printer: `"printer": "<name>"` at the top of the job.
  A `repeat` item is an area name or `{"area": "ЗаголовокТаблицы", "params": {"НомерСтраницы": "Страница {page}"}}`
  when the module fills the repeated area on every sheet; `{page}` becomes the number of the new sheet (sheets
  are counted by the job's page breaks, so the first one is 1). `before` lists areas the module outputs on the old
  sheet before the break (per-sheet totals: `{"with": ["ИтогоПоСтранице"], "before": ["ИтогоПоСтранице"],
  "repeat": [...]}`), same item form, `{page}` is the old sheet. Put them into `with` too when the module checks
  them together with the line, or they may spill onto the next sheet. Their sums are not computed: give values.
  `with` takes the same item form: give `params` when the area's height depends on them (an auto-height footer),
  or it is measured empty.
- `probes` (a list) or `probe` (one) — output after the form, from a new sheet, so they never change its own
  pagination; each repeats the area with one text parameter at every length from `from` to `to`, as typed and in
  CAPITALS (capitals are wider and wrap earlier). `rowHeight` here is the module's height formula as an
  expression of `n` (the length) with numbers, `+ - * / // %`, `ceil`, `floor`, `min`, `max` (anything else is
  refused), or a number for a fixed height; omit it when the module does not set the
  height. **Always probe every text column that wraps.** A height rule is usually wrong exactly between two
  line counts, and real data alone hides it: a check on all real names of a base passed while 62–70
  character names in capitals were cut.

Use realistic data for the rest: real names from the base and the maximum row count.

## Units (measured on 8.3.27 renders)

| Template value | Meaning |
|---|---|
| column `width` 1 | 0.2315 mm → `mm / 0.2315` |
| row `height` 1 | 0.0882 mm (¼ pt) → `mm / 0.0882` |
| `ВысотаСтроки` in BSL | points |
| `leftMargin` … in `printSettings` | hundredths of a millimetre (1000 = 10 mm) |

Default page margins 10 mm, so A4 portrait at 100 % fits about 190 mm ≈ 820 width units.
A wider layout is shrunk by auto-scale — fonts get smaller than intended. Height 24 is 2 mm, not a title row.

## Traps found the hard way

- **Picture anchors.** A drawing whose `end` sits on the same row as `begin` has zero height and prints as a
  hairline. End it at the start of the next row (`"end": {"row": R+1, "col": lastCol+1}`) and keep that row
  inside the same named area, otherwise `ПолучитьОбласть` does not copy the picture. Add `"line": "None"` or
  the picture gets a black frame. `pictureSize: "Stretch"` with a rectangle in the source proportions.
- **`rowStyle` with a border** borders every cell of the row, including columns beyond the layout. Style the
  cells, not the row (`WARN row-border`).
- **Row height.** Height `0` in a row format means auto. A template row without a fixed height grows with wrapped text (vendor TORG-12, UPD and act
  rows took 200-character names without a cut). A row with a fixed height clips silently, including bold
  headers that wrap. Turning `АвтоВысотаСтроки` on after output of a fixed-height row undercounted a two-line
  name in a merged cell in our test; set `ВысотаСтроки` from the text length instead, and probe the rule.
- **Word line spacing** (1.5, spacing after) cannot be set on a cell. Reproduce it with row heights, and split
  a paragraph Word wraps into two rows if the break must match.
- A `\n` inside DSL `text` is a forced line break.
- A page footer picture cannot be pinned to the page bottom; put it after the last area.
- **Pictures already in the template** (a sample barcode, a logo) print as they are unless the job replaces them
  through `drawings`. Vendor templates often carry a placeholder barcode that the module swaps in code; the
  render shows the placeholder.

## Tests

`python -I tests\run_tests.py` (with the interpreter `render.ps1` prints) renders 45 fixture cases on the real
platform and checks the script output and the PDF against expectations in `tests\cases.json`: clean layout,
each WARN, INFO and NOTE, clipped and fitting text, probes and height rules, page breaks, wide layout, `join`
side by side, a picture in a drawing, the ways to fail loudly, safety of the cache and output folders, and
drafts of a plain and an unusual form. Run it after changing anything in the skill.

## What it does not check

Code of the real print module (`Печать`, queries, БСП registration) does not run — only the template with the
data you give. Prove the module separately (build with module checks, the user's print in the base).

Page logic of a module is reproduced only through `breakIfNoFit` (break and repeat a header, with a sheet number
through `{page}`, per-sheet totals area through `before`). Sums the module computes per sheet are not: output those areas in the
job where you expect them, or check that part in the base. Neither is formatting the module changes at run time — a font,
colour or visibility set on `Области.<Имя>` in code (a bold chosen variant, a hidden row).
