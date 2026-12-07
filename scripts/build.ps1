# 生成 50 km 场景。等价于 roadpms-build（见 README「快速开始」）
# 用法：powershell -ExecutionPolicy Bypass -File scripts\build.ps1 [-DryRun]

param([switch]$DryRun)

$root = Split-Path $PSScriptRoot -Parent
$env:PYTHONPATH = Join-Path $root "src"
Push-Location $root
try {
    if ($DryRun) {
        python -m roadpms.cli.build_scenario --dry-run
    } else {
        python -m roadpms.cli.build_scenario
    }
} finally {
    Pop-Location
}
