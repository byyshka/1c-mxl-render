<#
.SYNOPSIS
  Render a 1C spreadsheet template (Template.xml) to PDF and PNG through a throwaway file infobase.
.DESCRIPTION
  Keeps a cached empty file infobase with a tiny service configuration (helper\cf): the template under
  test becomes its common template "Layout", the application module runs the job given in /C and closes
  the session. The code lives in the configuration, not in an external file, so 1C shows no
  unsafe-action warning and no one has to click anything. No working or client infobase is touched.
.EXAMPLE
  pwsh -NoProfile -File render.ps1 -Template C:\work\Template.xml -Job C:\work\job.json -Out C:\work\render
#>
param(
    [Parameter(Mandatory)][string]$Template,
    [Parameter(Mandatory)][string]$Job,
    [Parameter(Mandatory)][string]$Out,
    [string]$V8Path,
    [int]$Dpi = 110,
    [int]$TimeoutSec = 180,
    # Folder for the service infobase and logs. Give your own to keep a run apart from others; do not
    # redirect LOCALAPPDATA for that - 1C keeps its own user files there and breaks without them.
    [string]$CacheDir,
    # 1C runs with hidden windows; show them to see a dialog a run is stuck on.
    [switch]$ShowWindows,
    # Python with pymupdf; found on PATH or among the usual installs when not given (the MCP server passes its own).
    [string]$Python
)
$ErrorActionPreference = 'Stop'
# Callers (the MCP server, the tests) read the output as UTF-8; without a console pwsh wrote the OEM code page and
# the 1C error text arrived garbled.
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$watch = [Diagnostics.Stopwatch]::StartNew()
$skill = Split-Path $PSScriptRoot -Parent
$cache = if ($CacheDir) { [IO.Path]::GetFullPath($CacheDir) } else { Join-Path $env:LOCALAPPDATA 'mxl-render' }
$base = Join-Path $cache 'ib-cf'

if (-not $V8Path) {
    # Known folders, not environment variables: an MCP client may start the server with a trimmed environment.
    $V8Path = @('ProgramFiles', 'ProgramFilesX86') |
        ForEach-Object { Join-Path ([Environment]::GetFolderPath($_)) '1cv8' } | Where-Object { Test-Path $_ } |
        ForEach-Object { Get-ChildItem "$_\8.*\bin\1cv8.exe" -ErrorAction SilentlyContinue } |
        Sort-Object { [version]($_.Directory.Parent.Name) } -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if (-not $V8Path -or -not (Test-Path -LiteralPath $V8Path)) {
    throw "1cv8.exe not found under Program Files\1cv8 or Program Files (x86)\1cv8; pass -V8Path <path to 1cv8.exe>"
}
# -LiteralPath everywhere a user path goes: "[" and "]" are legal in Windows paths and wildcards for -Path.
foreach ($p in $Template, $Job) { if (-not (Test-Path -LiteralPath $p)) { throw "Not found: $p" } }

$hasPymupdf = { param($exe) $exe -and $(& $exe -I -c 'import pymupdf' 2>$null; $LASTEXITCODE -eq 0) }
if ($Python) {
    if (-not (& $hasPymupdf $Python)) { throw "-Python $Python cannot import pymupdf: $Python -m pip install pymupdf" }
} else {
    # The one on PATH first, then the per-user and the all-users installs (newest first).
    $Python = @((Get-Command python -ErrorAction SilentlyContinue).Source) +
        @("$env:LOCALAPPDATA\Programs\Python", [Environment]::GetFolderPath('ProgramFiles') | ForEach-Object {
            Get-ChildItem "$_\Python3*\python.exe" -ErrorAction SilentlyContinue | Sort-Object FullName -Descending |
                ForEach-Object FullName }) |
        Where-Object { & $hasPymupdf $_ } | Select-Object -First 1
}
if (-not $Python) {
    throw "No Python with pymupdf found: python -m pip install -r requirements.txt (not --user: the scripts run " +
        "with -I), or pass -Python <python.exe>"
}

New-Item -ItemType Directory -Force -Path $cache, $Out | Out-Null
$Out = [IO.Path]::GetFullPath((Resolve-Path -LiteralPath $Out).Path)
# Only this script's own outputs are removed, before anything else, so a failed run leaves no old pictures.
Get-ChildItem -LiteralPath $Out -File -ErrorAction SilentlyContinue | Where-Object {
    $_.Name -in 'auto.pdf', 's100.pdf', 'doc.mxl', 'info.txt', 'error.txt', 'job.run.json' -or
    $_.Name -match '^(auto|s100)_\d+\.png$' } | Remove-Item -Force

function Invoke-1C([string[]]$Arguments, [string]$Log, [int]$Timeout = $TimeoutSec) {
    # Hidden: the 1C client window flashed on every render (measured: visible from about 3 s to the end).
    $style = if ($ShowWindows) { 'Normal' } else { 'Hidden' }
    $proc = Start-Process $V8Path -PassThru -WindowStyle $style -ArgumentList ($Arguments + @("/Out`"$Log`"",
        '/DisableStartupDialogs', '/DisableStartupMessages'))
    if (-not $proc.WaitForExit($Timeout * 1000)) {
        $proc.Kill($true)
        throw "1C did not finish in $Timeout s, see $Log; rerun with -ShowWindows to see a dialog it may wait on"
    }
    $proc.ExitCode
}

$loadedHash = Join-Path $cache 'loaded.sha256'
if (-not (Test-Path -LiteralPath (Join-Path $base '1Cv8.1CD'))) {
    Remove-Item -LiteralPath $loadedHash -ErrorAction SilentlyContinue
    $null = Invoke-1C @('CREATEINFOBASE', "File=`"$base`"") "$cache\create.log"
    if (-not (Test-Path -LiteralPath (Join-Path $base '1Cv8.1CD'))) { throw "Infobase not created, see $cache\create.log" }
}

# Service configuration with the template under test, loaded into the cached infobase. The folder is recreated on
# every run, so a "cf" that is not this tool's copy (a configuration dump in a project given as -CacheDir) is
# never deleted.
$cf = Join-Path $cache 'cf'
if ((Test-Path -LiteralPath $cf) -and -not (Test-Path -LiteralPath "$cf\CommonModules\MxlRenderServer.xml")) {
    throw "$cf is not mxl-render's service configuration and would be deleted: give -CacheDir an empty folder of its own"
}
Remove-Item -LiteralPath $cf -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item -LiteralPath (Join-Path $skill 'helper\cf') $cf -Recurse
New-Item -ItemType Directory -Force -Path "$cf\CommonTemplates\Layout\Ext" | Out-Null
Copy-Item -LiteralPath $Template "$cf\CommonTemplates\Layout\Ext\Template.xml" -Force

# The configuration is loaded only when it differs from the last successful load (template and helper files):
# re-rendering one template with another job, as probes do, then costs one 1C launch instead of two.
$hash = (Get-ChildItem -LiteralPath $cf -Recurse -File | Sort-Object FullName | ForEach-Object {
    $_.FullName.Substring($cf.Length) + ':' + (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash }) -join "`n"
$hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($hash)))
if ((Test-Path -LiteralPath $loadedHash) -and (Get-Content -LiteralPath $loadedHash -Raw).Trim() -eq $hash) {
    "configuration unchanged since the last load: load skipped"
} else {
    Remove-Item -LiteralPath $loadedHash -ErrorAction SilentlyContinue
    $loadLog = Join-Path $cache 'load.log'
    $code = Invoke-1C @('DESIGNER', "/F`"$base`"", '/LoadConfigFromFiles', "`"$cf`"", '/UpdateDBCfg') $loadLog
    $loadText = Get-Content -LiteralPath $loadLog -Raw -ErrorAction SilentlyContinue
    # The exit code decides: a template 1C rejects gives code 1 and a log like "Исключение XDTO ..." with no
    # "error" word in it, and the previous template was then rendered with no error, run after run.
    if ($code -ne 0 -or $loadText -match 'шибк|rror') {
        $loadText; throw "Configuration load failed (exit code $code, bad Template.xml?), see $loadLog"
    }
    Set-Content -LiteralPath $loadedHash $hash
}

# Lint the template and write the job the helper runs (page margins taken from the template).
# A name of its own, so a job.json kept in -Out (draft writes it there) is never overwritten.
$jobCopy = Join-Path $Out 'job.run.json'
$jobDir = Split-Path (Resolve-Path -LiteralPath $Job).Path -Parent
$prepared = & $Python -I (Join-Path $PSScriptRoot 'prepare.py') $Template $Job $jobCopy $jobDir
if ($LASTEXITCODE -ne 0) { $prepared; throw "prepare.py failed" }
$prepared | Where-Object { $_ -notmatch '^layout-width-mm=' }
$layoutWidth = ($prepared | Where-Object { $_ -match '^layout-width-mm=' }) -replace '^layout-width-mm=', ''
# The helper prints through this printer unless the job names one; without it ПроверитьВывод may misjudge a sheet.
if (-not (Get-Content -LiteralPath $jobCopy -Raw | ConvertFrom-Json).printer -and
    -not (Get-CimInstance Win32_Printer -Filter "Name='Microsoft Print to PDF'" -ErrorAction SilentlyContinue)) {
    "NOTE printer: 'Microsoft Print to PDF' is not installed; page breaks may differ. Install it (Windows " +
    "features) or name an installed printer in the job: `"printer`": `"<name>`"."
}

$null = Invoke-1C @('ENTERPRISE', "/F`"$base`"", "/C`"$jobCopy`"") "$cache\run.log"

if (Test-Path -LiteralPath "$Out\error.txt") {
    Get-Content -LiteralPath "$Out\error.txt"; throw "Render failed, see $Out\error.txt"
}
if (-not (Test-Path -LiteralPath "$Out\auto.pdf")) { throw "No output; see $cache\run.log" }

$sheets = & $Python -I (Join-Path $PSScriptRoot 'pdf2png.py') $Out $Dpi
$sheets
if ($LASTEXITCODE -ne 0) { throw "pdf2png.py failed" }
& $Python -I (Join-Path $PSScriptRoot 'check.py') $Out
if ($LASTEXITCODE -ne 0) { throw "check.py failed" }
# Page counts come from the PDF files: КоличествоСтраниц() was one short of the exported PDF on a 25-sheet run.
$fit = ($sheets | Where-Object { $_ -match '^auto: (\d+) page' }) -replace '^auto: (\d+) page.*', '$1'
$full = ($sheets | Where-Object { $_ -match '^s100: (\d+) page' }) -replace '^s100: (\d+) page.*', '$1'
$info = (Get-Content -LiteralPath "$Out\info.txt") -replace '^pages_fit=(\d+); pages_100=(\d+)',
    "pages_fit=$fit; pages_100=$full (platform count: `$1 / `$2)"
Set-Content -LiteralPath "$Out\info.txt" $info -Encoding utf8
$info
# The sheet width is read from s100.pdf (pdf2png prints it), so the line holds for any paper size and orientation.
$margins = $info | Where-Object { $_ -match '^margins_mm=([\d.]+) ([\d.]+) ' } | Select-Object -First 1
$sheet = $sheets | Where-Object { $_ -match '^s100: .*sheet ([\d.]+) x ' } | Select-Object -First 1
if ($layoutWidth -and $margins -and $sheet) {
    $null = $margins -match '^margins_mm=([\d.]+) ([\d.]+) '
    $left, $right = [double]$Matches[1], [double]$Matches[2]
    $null = $sheet -match 'sheet ([\d.]+) x '
    $pageWidth = [math]::Round([double]$Matches[1])
    $printable = $pageWidth - $left - $right
    "layout: widest column set $layoutWidth mm, printable width $printable mm (sheet $pageWidth mm, margins $left+$right)" +
        $(if ([double]$layoutWidth -gt $printable) { " - wider by $([math]::Round([double]$layoutWidth - $printable, 1)) mm" } else { '' })
}
if (($info -join ' ') -match 'pages_fit=(\d+); pages_100=(\d+)' -and [int]$Matches[2] -gt [int]$Matches[1]) {
    "INFO scale: at 100 % the form takes $($Matches[2]) page(s), fitted - $($Matches[1]): it prints shrunk by " +
    "auto-scale (compare the layout line above: widest column set against printable width). Normal for " +
    "vendor forms built wider than the page; a defect when the form must keep real sizes (a Word or paper " +
    "blank) - then fit the columns into page width minus margins."
}
"python: $Python  (use it for measure.py)"
"render took $([math]::Round($watch.Elapsed.TotalSeconds, 1)) s"
"NOTE mxl-render is in testing: if something did not work, was unclear or missing, report it as an issue or a " +
"pull request in the 1c-mxl-render repository on GitHub (with the command and the output line)."
