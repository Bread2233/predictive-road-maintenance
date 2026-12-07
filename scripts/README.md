# scripts/ —— Windows 便捷脚本

这三个脚本只是把 README 里的命令包了一层（设置 `PYTHONPATH=src`、切到仓库根目录）。
**不是必需入口**：`roadpms-*`（或 `python -m roadpms.cli.*`）是唯一受支持的 CLI，
脚本里的参数与它们一一对应。

| 脚本 | 等价命令 | 用途 |
|---|---|---|
| `check_env.ps1` | — | 自检：Python / SUMO / PyYAML / pytest / traci，最后跑一遍测试 |
| `build.ps1 [-DryRun]` | `roadpms-build [--dry-run]` | 生成 50 km 路网与需求 |
| `run_all.ps1 [-Steps 43200] [-Seeds 42,43,44]` | `python -m roadpms.experiments.run_all` | 四臂跑批 + 汇总表 |

```powershell
powershell -ExecutionPolicy Bypass -File scripts\check_env.ps1
powershell -ExecutionPolicy Bypass -File scripts\build.ps1 -DryRun
powershell -ExecutionPolicy Bypass -File scripts\run_all.ps1 -Seeds 42,43,44
```

Linux / macOS 不需要它们，直接跑 README 里的等价命令即可。
