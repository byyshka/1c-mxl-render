"""After a render: report every job parameter value that did not make it onto the page as many times as asked.

Usage: python -I check.py <render dir>

A clipped cell never holds its whole value in the PDF text: wrapped lines below the row height are not output
at all, and text cut by the column width is output as the visible fragment only ("аризация товаров на").
So each value is counted: if the job prints it N times and the page text holds it whole fewer times, some of
its cells were cut by a row height or a column width.
Counting, not just searching, matters: the same amount or name in another, wider cell must not hide a cut
copy. Whitespace and line breaks are ignored in the comparison. Occurrences inside a longer job value that
contains the value are not counted for it. Not checked: values shorter than 3 characters and JSON numbers (1C
prints numbers by its own format, 1234.5 as "1 234,5"); a template text equal to the value counts as found.
"""
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import pymupdf

sys.stdout.reconfigure(encoding="utf-8")
out = Path(sys.argv[1])
job = json.load(open(out / "job.run.json", encoding="utf-8-sig"))


def norm(text):
    return re.sub(r"\s+", "", str(text))


# auto.pdf, not s100.pdf: at 100 % a form wider than the page is cut into side-by-side sheets and a value on the
# cut line splits in two; fitted to the page, sheets break only between rows.
page_text = norm("".join(page.get_text() for page in pymupdf.open(out / "auto.pdf")))

uses = defaultdict(list)  # normalised value -> [(output number, area, parameter, value, label, probe copy)]
for number, output in enumerate(job.get("outputs", []), 1):
    for name, value in (output.get("params") or {}).items():
        if isinstance(value, str) and len(value.strip()) >= 3:
            label = f"probe {output['probe']}" if output.get("probe") else f"{len(value)} chars"
            # Other parameters of a probe row are copies of the source row, not what the probe tests.
            copy = bool(output.get("probeParam")) and name != output["probeParam"]
            uses[norm(value)].append((number, output.get("area"), name, value, label, copy))


def occurrences(text, part):
    count, start = 0, text.find(part)
    while start >= 0:
        count, start = count + 1, text.find(part, start + len(part))
    return count


# Longest values first; each whole occurrence found is cut out of the page text, so a shorter value is not found
# inside it: a probe value is the start of the next longer one, and a cut 69-character name was found inside a
# whole 72-character one.
remaining, found_of = page_text, {}
for key in sorted(uses, key=len, reverse=True):
    found_of[key] = occurrences(remaining, key)
    remaining = remaining.replace(key, "\0", min(found_of[key], len(uses[key])))

clipped = 0
for key, places in uses.items():
    found = found_of[key]
    if found >= len(places):
        continue
    sources = [p for p in places if not p[5]]
    # Whole copies on the page are credited to the job's own outputs first; only the rest falls on probe copies.
    missing = max(0, len(sources) - found)
    copies_missing = len(places) - found - missing
    where = "; ".join(f"output {n} ({area}).{name}" for n, area, name, _, _, _ in (sources or places))
    _, _, _, value, label, _ = (sources or places)[0]
    if missing:
        clipped += missing
        print(f"CLIPPED: {value!r} ({label}) is printed {len(sources)} time(s) by the job, found whole "
              f"{found}: {missing} cut. Where it is used: {where[:300]}")
    if copies_missing:
        print(f"NOTE probe-copy: {value!r} is copied into {len(places) - len(sources)} probe row(s) and {copies_missing}"
              f" of the copies are cut. The probe does not test this parameter; a render without probes checks it.")
print(f"clip check: {clipped} clipped value(s)")
