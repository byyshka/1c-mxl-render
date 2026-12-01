"""Run the mxl-render test cases against a real 1C:Enterprise install.

Usage: python -I tests/run_tests.py [case-number ...]

Each case renders a fixture template with render.ps1 and compares the script output and the produced PDF
with the expectations in cases.json. Nothing is mocked: a case passes only if 1C really produced that page.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pymupdf

sys.stdout.reconfigure(encoding="utf-8")
HERE = Path(__file__).resolve().parent
RENDER = HERE.parent / "scripts" / "render.ps1"
WORK = Path(os.environ.get("LOCALAPPDATA", str(HERE))) / "mxl-render" / "test-work"
cases = json.load(open(HERE / "cases.json", encoding="utf-8"))["cases"]
selected = {int(a) for a in sys.argv[1:]} or set(range(1, len(cases) + 1))


def check(case, number):
    job_file = HERE / f".case-{number}.json"
    out = WORK / case.get("out_dir", f"case-{number}")
    template = HERE / case["template"]
    prefix = ""
    # "files_in_out": template and job.json sit in the output folder, as after a draft written there; the job file
    # must come out of the render unchanged.
    if case.get("files_in_out"):
        out.mkdir(parents=True, exist_ok=True)
        template = out / "Template.xml"
        template.write_bytes((HERE / case["template"]).read_bytes())
        job_file = out / "job.json"
    # "foreign_cf": the cache folder already holds a "cf" that is not the tool's (a configuration dump).
    if case.get("foreign_cf"):
        (WORK / case["cache_dir"] / "cf").mkdir(parents=True, exist_ok=True)
        (WORK / case["cache_dir"] / "cf" / "keep.txt").write_text("a user's file", encoding="utf-8")
    if "draft" in case:
        made = subprocess.run([sys.executable, "-I", str(HERE.parent / "scripts" / "draft.py"), str(HERE / case["template"]),
                               str(job_file)] + [str(HERE / a) if a.startswith("fixtures/") else a for a in case["draft"]], capture_output=True, text=True, encoding="utf-8",
                              errors="replace")
        prefix = made.stdout + made.stderr
    else:
        job_file.write_text(json.dumps(case["job"], ensure_ascii=False), encoding="utf-8")
    if "keeps_file" in case["expect"]:  # a user's own file in the output folder must survive the render
        out.mkdir(parents=True, exist_ok=True)
        (out / case["expect"]["keeps_file"]).write_text("not a render output", encoding="utf-8")
    job_before = job_file.read_bytes()
    try:
        for _ in range(case.get("runs", 1)):  # "runs": 2 checks what a repeated render of the same template does
            run = subprocess.run(["pwsh", "-NoProfile", "-File", str(RENDER), "-Template", str(template),
                                  "-Job", str(job_file), "-Out", str(out)]
                                 + (["-CacheDir", str(WORK / case["cache_dir"])] if "cache_dir" in case else []),
                                 capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        job_after = job_file.read_bytes()
    finally:
        job_file.unlink(missing_ok=True)
    text = prefix + run.stdout + run.stderr
    expect, failures = case["expect"], []
    if case.get("files_in_out") and job_after != job_before:
        failures.append("job.json in the output folder was changed by the render")

    if expect["exit"] == "nonzero":
        if run.returncode == 0:
            failures.append("expected a failure, render succeeded")
    elif run.returncode != expect["exit"]:
        failures.append(f"exit {run.returncode}, expected {expect['exit']}")
    if "file_exists" in expect and not (WORK / expect["file_exists"]).exists():
        failures.append(f"{expect['file_exists']} not created under {WORK}")
    if "keeps_file" in expect and not (out / expect["keeps_file"]).exists():
        failures.append(f"{expect['keeps_file']} in the output folder was deleted")
    if "output_lacks" in expect and expect["output_lacks"] in text:
        failures.append(f"output has {expect['output_lacks']!r}")
    if "output_contains" in expect and expect["output_contains"] not in text:
        failures.append(f"output has no {expect['output_contains']!r}")

    if run.returncode == 0:
        warns = sorted(set(re.findall(r"WARN ([\w-]+):", text)) - {"scale"})
        if "warn" in expect and warns != sorted(expect["warn"]):
            failures.append(f"warnings {warns}, expected {expect['warn']}")
        found = re.search(r"clip check: (\d+)", text)
        clipped = int(found.group(1)) if found else None
        want = expect.get("clipped")
        if want == ">0" and not clipped:
            failures.append(f"clipped {clipped}, expected more than 0")
        elif isinstance(want, int) and clipped != want:
            failures.append(f"clipped {clipped}, expected {want}")
        if "scale" in expect and ("INFO scale" in text) != expect["scale"]:
            failures.append(f"scale warning {'present' if 'INFO scale' in text else 'absent'}, "
                            f"expected {'present' if expect['scale'] else 'absent'}")
        pages = re.search(r"pages_fit=(\d+)", text)
        if "pages_fit" in expect and (not pages or int(pages.group(1)) != expect["pages_fit"]):
            failures.append(f"pages_fit {pages.group(1) if pages else None}, expected {expect['pages_fit']}")
        if "pages_fit_min" in expect and (not pages or int(pages.group(1)) < expect["pages_fit_min"]):
            failures.append(f"pages_fit {pages.group(1) if pages else None}, expected at least {expect['pages_fit_min']}")
        if "text_on_every_page" in expect:
            fitted = pymupdf.open(out / "auto.pdf")
            missing = [i + 1 for i, page in enumerate(fitted) if expect["text_on_every_page"] not in page.get_text()]
            if missing:
                failures.append(f"{expect['text_on_every_page']!r} missing on sheet(s) {missing}")
        for wanted, count in expect.get("text_count", {}).items():
            fitted = pymupdf.open(out / "auto.pdf")
            found = sum(page.get_text().count(wanted) for page in fitted)
            if found != count:
                failures.append(f"{wanted!r} printed {found} time(s), expected {count}")
        for sheet, wanted in expect.get("page_text", {}).items():
            fitted = pymupdf.open(out / "auto.pdf")
            if int(sheet) > len(fitted) or wanted not in fitted[int(sheet) - 1].get_text():
                failures.append(f"{wanted!r} not on sheet {sheet}")
        pdf = pymupdf.open(out / "s100.pdf")
        if "same_line" in expect:
            spans = {s["text"].strip(): s["bbox"] for b in pdf[0].get_text("dict")["blocks"]
                     for l in b.get("lines", []) for s in l["spans"]}
            boxes = [spans.get(t) for t in expect["same_line"]]
            if None in boxes:
                failures.append(f"not all of {expect['same_line']} found on page 1")
            elif max(b[1] for b in boxes) - min(b[1] for b in boxes) > 1 or \
                    [b[0] for b in boxes] != sorted(b[0] for b in boxes):
                failures.append(f"{expect['same_line']} are not left to right on one line: {boxes}")
        if "images" in expect:
            images = len(pdf[0].get_images())
            if images < expect["images"]:
                failures.append(f"{images} image(s) on page 1, expected at least {expect['images']}")
    return failures, text


passed = 0
for number, case in enumerate(cases, 1):
    if number not in selected:
        continue
    failures, text = check(case, number)
    if failures:
        print(f"FAIL {number}. {case['name']}")
        for failure in failures:
            print(f"     - {failure}")
        print("     render output:\n       " + "\n       ".join(text.strip().splitlines()[-12:]))
    else:
        passed += 1
        print(f"PASS {number}. {case['name']}")
print(f"\n{passed} of {len(selected)} passed")
sys.exit(0 if passed == len(selected) else 1)
