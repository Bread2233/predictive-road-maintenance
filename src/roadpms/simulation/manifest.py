"""每次运行的 `manifest.json`：让一个 run 目录脱离 sqlite 也能自证。

为什么需要它（而不是只靠 `run.db`）：

1. **提交物要能自查**：评审拿到 `outputs/runs/<run_id>/` 时，`manifest.json`
   能直接读出 seed、SUMO 版本、config_hash、git commit 与关键结果；
2. **防"改过参数再交结果"**：`config_hash` 覆盖全部 yaml，`resource_scale` /
   `budget_per_window` / `max_orders_per_window` 单独列出——资源梯度实验里
   同一策略有多个版本，靠 run_id 猜不可靠；
3. **不重复事实**：内容全部从 `sim_run` / `v_run_summary` / `sql/backlog.sql`
   读出来，Python 不另算一遍（口径唯一）。

写盘时机：`finish_run` 之后。此时 `finished_at`、`notes`、成本台账都已落库。
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from roadpms.database import repo


def build_manifest(con: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """从 DB 组装 manifest（纯读，可在测试里用临时库调用）。"""
    row = con.execute("SELECT * FROM sim_run WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        raise ValueError(f"sim_run 里没有 run_id={run_id!r}")

    def _param(key: str, default: Any = None) -> Any:
        # cast=None：返回字符串原值，避免把 "1.0" 之外的写法静默改掉
        return repo.get_param(con, key, default, cast=None)

    summary_rows = [
        dict(item)
        for item in con.execute("SELECT * FROM v_run_summary WHERE run_id = ?", (run_id,))
    ]
    summary = summary_rows[0] if summary_rows else {}
    backlog = repo.renewal_backlog(con)

    # 历史运行（manifest 功能之前）notes 里没有 steps：回退到 KPI 时间序列的最大步，
    # 而不是留 null——null 会让人以为"这一跑没跑完"。
    max_step = con.execute(
        "SELECT MAX(step) FROM kpi_timeseries WHERE run_id = ?", (run_id,)
    ).fetchone()[0]

    notes_raw = row["notes"]
    try:
        notes = json.loads(notes_raw) if notes_raw else {}
    except (TypeError, ValueError):
        notes = {"raw": notes_raw}

    return {
        "schema": 1,
        "run_id": row["run_id"],
        "scenario": row["scenario"],
        "strategy": row["strategy"],
        "seed": row["seed"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "git_commit": row["git_commit"],
        "sumo_version": row["sumo_version"],
        "config_hash": row["config_hash"],
        "simulation": {
            "step_length_s": row["step_length_s"],
            "steps": notes.get("steps") or max_step,
        },
        "resources": {
            "budget_per_window": _param("budget_per_window"),
            "budget_multiplier": _param("budget_multiplier"),
            "max_orders_per_window": _param("budget_max_orders"),
            "resource_scale": _param("resource_scale", "1.0"),
        },
        "result": {
            "passages": summary.get("passages"),
            "failures": summary.get("failures"),
            "repairs_done": summary.get("repairs_done"),
            "mean_health": summary.get("mean_health"),
            "agency_cost": summary.get("agency_cost"),
            "user_cost": summary.get("user_cost"),
            "rebuild_liability": backlog.get("rebuild_liability"),
            "failed_edges_at_end": backlog.get("failed_edges"),
            "network_km": backlog.get("network_km"),
            "uptime_pct": notes.get("uptime_pct"),
            "completion_rate": notes.get("completion_rate"),
        },
        "notes": notes,
    }


def write_manifest(path: str | Path, manifest: dict[str, Any]) -> Path:
    """写到 run 目录下的 `manifest.json`（UTF-8，不转义中文）。"""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    return target
