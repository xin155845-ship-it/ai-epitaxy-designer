$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
Write-Host 'AI Epitaxy Designer - local scientific workbench'
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'Python 3.14 is required. Install it and run again.' }
}
$epitaxyPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
$lockHash = (& $epitaxyPython -c "import hashlib; print(hashlib.sha256(open('requirements.lock.txt','rb').read()).hexdigest())").Trim()
$installedHash = if (Test-Path -LiteralPath '.venv\epitaxy-lock.txt') { (Get-Content -LiteralPath '.venv\epitaxy-lock.txt' -Raw).Trim() } else { '' }
if ($installedHash -ne $lockHash) {
    Write-Host 'Installing locked dependencies into project .venv (first run requires network)...'
    & $epitaxyPython -m pip install -r requirements.lock.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed. Check network and Python version.' }
    Set-Content -LiteralPath '.venv\epitaxy-lock.txt' -Value $lockHash
}
& $epitaxyPython desktop.py @args
if ($LASTEXITCODE -ne 0) { throw 'Desktop application stopped with an error.' }
