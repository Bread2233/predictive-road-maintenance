# 环境自检
# 用法：powershell -ExecutionPolicy Bypass -File scripts\check_env.ps1

$ErrorActionPreference = "Continue"
$root = Split-Path $PSScriptRoot -Parent
$env:PYTHONPATH = Join-Path $root "src"

Write-Host "== python ==" -ForegroundColor Cyan
python --version

Write-Host "`n== sumo ==" -ForegroundColor Cyan
Write-Host "SUMO_HOME = $env:SUMO_HOME"
$sumo = Get-Command sumo -ErrorAction SilentlyContinue
if ($sumo) {
    sumo --version | Select-Object -First 1
    Write-Host "sumo     = $($sumo.Source)"
} else {
    Write-Warning "sumo 不在 PATH，P1 生成路网时会失败"
}

Write-Host "`n== python packages ==" -ForegroundColor Cyan
python -c "import yaml, pytest; print('pyyaml', yaml.__version__, '| pytest', pytest.__version__)"

Write-Host "`n== traci / sumolib ==" -ForegroundColor Cyan
python -c "import sys, os; sys.path.insert(0, os.path.join(os.environ['SUMO_HOME'], 'tools')); import traci, sumolib; print('traci OK:', traci.__file__)" 2>&1 |
    Select-Object -First 2

Write-Host "`n== tests ==" -ForegroundColor Cyan
Push-Location $root
python -m pytest -q
Pop-Location
