# Run the backend tests on LINUX, from Windows, in a throwaway container (slice BB, task 2; docs/linux-tests.md).
#
# Why: the git-branch step was written and tested on Windows. Linux has things Windows does not (an executable bit, a trailing space in a
# folder name, a backslash that is only a letter), and a Windows-only test can hide there. This runs the same tests on real Linux git.
#
# What it does: exports the LAST COMMIT (`git archive HEAD`, with no line-ending conversion, so the files are exactly what a Linux
# checkout holds), builds a small image once (Python + git + a non-root user + the dev requirements; the tag is made from the
# requirements, so a change to them builds a new image), and runs pytest in a container that has no secret and no access to the repository
# folder (the export is mounted read-only and copied inside). Nothing in the repository is changed. UNCOMMITTED changes are NOT tested.
# Before pytest the container fetches every grammar the graph can use (up to 3 tries): the grammar pack downloads each one the first time a test needs it, and a network that fails
# at that moment (6 workers at once) skipped those tests with an unknown reason, so the gate said "unclear" (2 of 3 runs on 2026-12-22).
#
# Needs Docker inside WSL (docs/sandbox-wsl.md). The distribution is skillforge-ubuntu, or SKILLFORGE_WSL_DISTRO.
#
#   powershell -File scripts\linux-tests.ps1                                  # the whole suite on 6 workers
#   powershell -File scripts\linux-tests.ps1 -PytestArgs "-n 6 -m real_git"   # only the tests that start a real git
#   powershell -File scripts\linux-tests.ps1 -PytestArgs "tests/test_commit_make.py -k trailing"
# A value with a space needs single quotes inside: -PytestArgs "-n 6 -m 'not real_git'". The exit code is pytest's.
param(
    [string]$PytestArgs = "-n 6",
    [string]$Distro = $(if ($env:SKILLFORGE_WSL_DISTRO) { $env:SKILLFORGE_WSL_DISTRO } else { "skillforge-ubuntu" })
)
$ErrorActionPreference = "Stop"

$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$work = Join-Path ([System.IO.Path]::GetTempPath()) "skillforge-linux-tests"
if (Test-Path $work) { Remove-Item -Recurse -Force $work }
New-Item -ItemType Directory -Force (Join-Path $work "src") | Out-Null
New-Item -ItemType Directory -Force (Join-Path $work "image") | Out-Null

if (git -C $repo status --porcelain) { Write-Host "Note: uncommitted changes are NOT part of this run (it tests the last commit)." }
$commit = (git -C $repo rev-parse --short HEAD).Trim()

# 1. The last commit, as plain files. `core.autocrlf=false`: this machine's setting would otherwise turn every line ending into CRLF in the export.
#    tar runs INSIDE the work folder with relative names: GNU tar (the one Git for Windows brings) reads "C:" in a file name as a remote host.
git -C $repo -c core.autocrlf=false archive --format=tar -o (Join-Path $work "head.tar") HEAD
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }
Push-Location $work
try { tar -xf head.tar -C src } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { throw "could not unpack the export" }

# 2. The image, built once per set of requirements.
$backend = Join-Path $work "src\backend"
$tag = ((Get-FileHash -Algorithm SHA256 (Join-Path $backend "requirements.txt")).Hash.Substring(0, 8) + (Get-FileHash -Algorithm SHA256 (Join-Path $backend "requirements-dev.txt")).Hash.Substring(0, 8) + (Get-FileHash -Algorithm SHA256 (Join-Path $backend "constraints.txt")).Hash.Substring(0, 8)).ToLower()
$image = "aiskills-linux-tests:$tag"
if (-not (wsl.exe -d $Distro --exec docker images -q $image)) {
    Write-Host "Building the image $image (once; it downloads Python packages)..."
    Copy-Item (Join-Path $PSScriptRoot "linux-tests\Dockerfile") (Join-Path $work "image")
    Copy-Item (Join-Path $backend "requirements.txt"), (Join-Path $backend "requirements-dev.txt"), (Join-Path $backend "constraints.txt") (Join-Path $work "image")
    $imageDir = (wsl.exe -d $Distro --exec wslpath -a (Join-Path $work "image")).Trim()
    wsl.exe -d $Distro --exec docker build -t $image $imageDir
    if ($LASTEXITCODE -ne 0) { throw "the image could not be built" }
}

# 3. The tests: the export is mounted read-only and copied inside the container, so even a test that writes next to the code writes in a copy.
$srcDir = (wsl.exe -d $Distro --exec wslpath -a (Join-Path $work "src")).Trim()
Write-Host "Linux tests of commit $commit on $image : pytest $PytestArgs"
wsl.exe -d $Distro --exec docker run --rm -v "${srcDir}:/src:ro" $image sh -c "cp -r /src /tmp/work && cd /tmp/work/backend && git --version && { for i in 1 2 3; do python -m skillforge languages --download-all > /tmp/grammars.log 2>&1; grep -q '^FAIL' /tmp/grammars.log || break; done; echo grammars fetched:; grep -c '^ok' /tmp/grammars.log; echo grammars not fetched:; grep -c '^FAIL' /tmp/grammars.log; } ; python -m pytest $PytestArgs -rfEs"
exit $LASTEXITCODE
