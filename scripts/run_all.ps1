# 四臂跑批 + 对比。等价于 python -m roadpms.experiments.run_all（需 SUMO）
# 用法：powershell -ExecutionPolicy Bypass -File scripts\run_all.ps1 [-Steps 43200] [-Seeds 42,43,44]

param(
    [int]$Steps = 43200,
    [int[]]$Seeds = @(42),
    [string]$Summary = "outputs/compare.md"
)

$root = Split-Path $PSScriptRoot -Parent
$env:PYTHONPATH = Join-Path $root "src"
Push-Location $root
try {
    python -m roadpms.experiments.run_all `
        --steps $Steps `
        --seeds $Seeds `
        --reference do_nothing `
        --summary $Summary
} finally {
    Pop-Location
}
