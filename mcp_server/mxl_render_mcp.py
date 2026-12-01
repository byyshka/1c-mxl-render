"""MCP server (stdio) for mxl-render: the same scripts as the skill, called as tools.

Run: python -I mcp_server/mxl_render_mcp.py   (needs the `mcp` package; render needs pymupdf and 1C 8.3)

Tools:
  render  - render.ps1: a template and a job -> PDF, PNG and the check lines (WARN, CLIPPED, INFO, layout)
  draft   - draft.py: a first job.json from a template (and the print module)
  measure - measure.py: lines and text of a rendered PDF in millimetres

No logic of its own: every tool runs the script next to it and returns the script output, so the server and
the skill never disagree. The job format and how to read the output are in SKILL.md.
"""
import glob
import os
import shutil
import subprocess
import sys
import time

try:  # mcp 2.x renamed FastMCP to MCPServer; the decorator API is the same
    from mcp.server.mcpserver import MCPServer as Server
except ImportError:
    from mcp.server.fastmcp import FastMCP as Server

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL, "scripts")

server = Server("mxl-render", instructions=(
    "Renders a 1C print form layout (MXL Template.xml) to PDF and PNG through a throwaway file infobase and "
    "reports layout defects. Read SKILL.md next to this server for the job format and the meaning of every "
    "output line before the first call. All paths must be absolute."))


class PathError(ValueError):
    pass


def absolute(name, path, must_exist=True):
    if not path or not os.path.isabs(path):
        raise PathError(f"{name} must be an absolute path, got {path!r}")
    if must_exist and not os.path.exists(path):
        raise PathError(f"{name} not found: {path}")
    return os.path.normpath(path)


def plain_errors(tool):
    """A bad argument comes back as text: an exception reaches the agent only as "Error executing tool"."""
    def wrapper(*args, **kwargs):
        try:
            return tool(*args, **kwargs)
        except PathError as error:
            return f"error: {error}"
    wrapper.__name__, wrapper.__doc__ = tool.__name__, tool.__doc__
    wrapper.__signature__ = __import__("inspect").signature(tool)
    wrapper.__annotations__ = tool.__annotations__
    return wrapper


def run(command, timeout):
    try:
        done = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout)
    except subprocess.TimeoutExpired:
        return f"timed out after {timeout} s: {' '.join(command)}"
    text = (done.stdout + done.stderr).strip()
    return text + ("" if done.returncode == 0 else f"\nexit code {done.returncode}")


@server.tool()
@plain_errors
def render(template: str, job: str, out: str, cache_dir: str = "", timeout_sec: int = 180) -> str:
    """Render a Template.xml by a job.json into the folder `out`.

    Returns the script output: WARN / CLIPPED / INFO lines, the layout width line, info.txt (margins,
    orientation, page counts) and the list of PNG files to look at (auto_N.png fit to page, s100_N.png at
    100 %). Every WARN and CLIPPED line is a defect. `cache_dir` keeps this run's service infobase apart from
    other runs. A run takes about 15 s (the first one creates the infobase), with probe rows up to 30 s.
    """
    shell = shutil.which("pwsh")  # PowerShell 7: render.ps1 relies on its Start-Process and Kill(tree)
    if not shell:
        return "PowerShell 7 (pwsh) not found: install it, Windows PowerShell 5.1 is not supported"
    command = [shell, "-NoProfile", "-File", os.path.join(SCRIPTS, "render.ps1"),
               "-Template", absolute("template", template), "-Job", absolute("job", job),
               "-Out", absolute("out", out, must_exist=False), "-TimeoutSec", str(timeout_sec),
               # This interpreter has pymupdf too (requirements.txt): render.ps1 would otherwise look on PATH only.
               "-Python", sys.executable]
    if cache_dir:
        command += ["-CacheDir", absolute("cache_dir", cache_dir, must_exist=False)]
    started = time.time() - 1
    # Up to three 1C launches (create, load, run), each with its own timeout: render.ps1 stops them first.
    output = run(command, timeout_sec * 3 + 120)
    # The interpreter line is for shell users running measure.py; through MCP there is the measure tool.
    text = "\n".join(line for line in output.splitlines() if not line.startswith("python: "))
    fresh = lambda path: os.path.exists(path) and os.path.getmtime(path) >= started  # never a previous run's file
    files = [os.path.join(out, name) for name in ("auto.pdf", "s100.pdf", "info.txt", "doc.mxl", "job.run.json")
             if fresh(os.path.join(out, name))]
    pictures = sorted(p for p in glob.glob(os.path.join(out, "*.png")) if fresh(p))
    return (text + ("\nfiles:\n" + "\n".join(files) if files else "")
            + ("\npictures:\n" + "\n".join(pictures) if pictures else ""))


@server.tool()
@plain_errors
def draft(template: str, job: str, module: str = "", line: str = "", probe_param: str = "", rows: int = 3) -> str:
    """Write a draft job.json for a template: every named row area top to bottom, every parameter filled,
    the line area repeated `rows` times, a probe for its text column.

    `module` is the print module (ObjectModule.bsl): parameters it never mentions are left empty and listed.
    `line` / `probe_param` name the line area and the probed column when the draft cannot guess them.
    Edit the draft as SKILL.md says (alternative areas, orientation, page breaks, breakIfNoFit) before render.
    """
    command = [sys.executable, "-I", os.path.join(SCRIPTS, "draft.py"), absolute("template", template),
               absolute("job", job, must_exist=False), "--rows", str(rows)]
    if module:
        command += ["--module", absolute("module", module)]
    if line:
        command += ["--line", line]
    if probe_param:
        command += ["--probe-param", probe_param]
    return run(command, 120)


@server.tool()
@plain_errors
def measure(pdf: str, sheet: int = 0, crop_y0_mm: float = -1, crop_y1_mm: float = -1, crop_png: str = "") -> str:
    """Measure a rendered PDF (use s100.pdf): sheet size, then per sheet x of vertical lines, y of horizontal
    lines and every text span with position and font size, all in mm. Without `sheet` every sheet is printed,
    which is long for a wide form split into many sheets at 100 %; `sheet` (1-based) reads one.
    `crop_y0_mm`, `crop_y1_mm` and `crop_png` save a zoomed strip of the sheet (200 dpi) to check borders
    and clipping; with a crop only the strip is saved, call again without it to measure.
    """
    command = [sys.executable, "-I", os.path.join(SCRIPTS, "measure.py"), absolute("pdf", pdf)]
    if sheet:
        command.append(str(sheet))
    if crop_png:
        command += ["--crop", str(crop_y0_mm), str(crop_y1_mm), absolute("crop_png", crop_png, must_exist=False)]
    return run(command, 120)


if __name__ == "__main__":
    server.run("stdio")
