"""看板的数据层：只读、无 streamlit、无 pandas。

为什么单独一层：

1. **Streamlit 脚本没法在 pytest 里跑**（需要 runtime 与浏览器会话）。把"读什么、
   怎么算"抽到这里，测试就能覆盖真实 SQL；`app.py` 只负责排版。
2. **口径唯一**：LCC 走 `analytics.lcca.cycle_lcc`，工单口径走 `repo.order_stats`，
   负债走 `backlog.sql`——看板不另算一遍，否则同一张表会出现两个数。
3. **只读**：所有函数只接受 `readonly=True` 的连接。看板不改任何事实，
   这也是 `docs/architecture.md` 里 "M6 只读 M3" 的落地方式。

一次运行 = 一个 `run.db`，所以除 `discover_runs` 外都不需要 run_id 去过滤别的运行。
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from roadpms.analytics.lcca import cycle_lcc
from roadpms.common.paths import RUNS_DIR
from roadpms.database import repo
from roadpms.database.connection import connect

STRATEGY_LABELS = {
    "do_nothing": "A0 不养护",
    "reactive": "A1 反应式",
    "uniform": "A2 均匀预防",
    "priority_preventive": "A3 优先级预防",
}

COST_LABELS = {
    "agency_routine": "局方·日常",
    "agency_repair": "局方·修复",
    "agency_rebuild": "局方·重建",
    "user_delay": "用户·延误",
    "user_detour": "用户·绕行",
    "user_voc": "用户·运营",
}

# 与 001_init.sql 的 CHECK 一致：ok / degraded / restricted / failed / repair
STATUS_LABELS = {
    "ok": "正常",
    "degraded": "退化",
    "restricted": "限速",
    "failed": "失效",
    "repair": "施工中",
}


@dataclass(frozen=True, slots=True)
class RunRef:
    """一个可选的运行（目录名 + 元数据，不含重数据）。"""

    run_id: str
    db_path: Path
    strategy: str
    seed: int
    started_at: str | None
    finished_at: str | None
    resource_scale: float
    group: str  # "main" | "gradient"

    @property
    def strategy_label(self) -> str:
        return STRATEGY_LABELS.get(self.strategy, self.strategy or "?")

    @property
    def label(self) -> str:
        """下拉框显示用：策略 · seed · 资源系数（非 1 时才写）。"""
        parts = [f"{self.strategy_label} · s{self.seed}"]
        if self.resource_scale != 1.0:
            parts.append(f"×{self.resource_scale:g}")
        if self.group != "main":
            parts.append(f"[{self.group}]")
        return " ".join(parts)

    @property
    def finished(self) -> bool:
        return bool(self.finished_at)


# ---------------------------------------------------------------------------
# 发现运行
# ---------------------------------------------------------------------------
def _default_roots() -> list[tuple[str, Path]]:
    base = Path(RUNS_DIR)
    roots = [("main", base)]
    gradient = base.parent / "gradient"
    if gradient.exists():
        roots.append(("gradient", gradient))
    return roots


def discover_runs(
    runs_dir: str | Path | None = None,
    *,
    gradient_dir: str | Path | None = None,
    include_unfinished: bool = True,
) -> list[RunRef]:
    """扫描 ``*/run.db``，按开始时间倒序返回。

    资源梯度运行在 ``outputs/gradient/``（ADR-0019），这里一起列出来并打标签，
    因为"同一策略在 ×0.5/×1/×2 下各一条"正是看板要让人看出来的东西。
    """
    if runs_dir is None and gradient_dir is None:
        roots = _default_roots()
    else:
        base = Path(runs_dir) if runs_dir is not None else Path(RUNS_DIR)
        roots = [("main", base)]
        grad = Path(gradient_dir) if gradient_dir is not None else base.parent / "gradient"
        if grad.exists():
            roots.append(("gradient", grad))
    found: list[RunRef] = []
    for group, root in roots:
        if not root.exists():
            continue
        for db_path in sorted(root.glob("*/run.db")):
            ref = _read_ref(db_path, group)
            if ref is None:
                continue
            if not include_unfinished and not ref.finished:
                continue
            found.append(ref)
    # 先按时间倒序，再**稳定**地把主实验排到前面：默认打开的是主实验，
    # 而不是最新的梯度运行（梯度是补充实验，不该抢首屏）。
    found.sort(key=lambda r: (r.started_at or "", r.run_id), reverse=True)
    found.sort(key=lambda r: 0 if r.group == "main" else 1)
    return found


def _read_ref(db_path: Path, group: str) -> RunRef | None:
    try:
        con = connect(db_path, readonly=True)
    except (FileNotFoundError, sqlite3.DatabaseError):
        return None
    try:
        row = con.execute(
            """
            SELECT run_id, strategy, seed, started_at, finished_at
              FROM sim_run ORDER BY started_at DESC LIMIT 1
            """
        ).fetchone()
        if row is None:
            return None
        scale = repo.get_param(con, "resource_scale", 1.0)
    except sqlite3.OperationalError:
        return None
    finally:
        con.close()
    return RunRef(
        run_id=str(row["run_id"]),
        db_path=db_path,
        strategy=str(row["strategy"] or ""),
        seed=int(row["seed"] or 0),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
        resource_scale=float(scale or 1.0),
        group=group,
    )


# ---------------------------------------------------------------------------
# 单次运行
# ---------------------------------------------------------------------------
def _notes(con: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    row = con.execute("SELECT notes FROM sim_run WHERE run_id = ?", (run_id,)).fetchone()
    if row is None or not row["notes"]:
        return {}
    try:
        return json.loads(row["notes"])
    except (TypeError, ValueError):
        return {}


def run_overview(con: sqlite3.Connection, run_id: str) -> dict[str, Any]:
    """一页摘要：可用率、失效、工单、成本、周期 LCC。

    所有金额来自 `cost_ledger` 与 `backlog.sql`，LCC 由 `cycle_lcc` 统一算，
    与 `roadpms-compare` / HTML 报告逐格一致。
    """
    row = con.execute("SELECT * FROM v_run_summary WHERE run_id = ?", (run_id,)).fetchone()
    if row is None:
        return {}
    summary = dict(row)

    notes = _notes(con, run_id)
    orders = repo.order_stats(con, run_id)
    backlog = repo.renewal_backlog(con)

    agency = float(summary.get("agency_cost") or 0.0)
    user = float(summary.get("user_cost") or 0.0)
    liability = float(backlog.get("rebuild_liability") or 0.0)
    network_km = float(backlog.get("network_km") or 0.0)
    rate = float(repo.get_param(con, "discount_rate", 0.05))
    years = float(repo.get_param(con, "analysis_years", 20.0))

    lcc: dict[str, float] = {}
    if network_km > 0:
        lcc = cycle_lcc(
            agency_cost=agency,
            user_cost=user,
            rebuild_liability=liability,
            rate=rate,
            years=years,
            network_km=network_km,
        )

    uptime = notes.get("uptime_pct")
    if uptime is None:
        avg = con.execute(
            "SELECT AVG(network_uptime) FROM kpi_timeseries WHERE run_id = ?", (run_id,)
        ).fetchone()[0]
        if avg is None:
            uptime = None
        else:
            # kpi_timeseries.network_uptime 是 0..1 的小数（不是百分数）
            avg = float(avg)
            uptime = avg * 100.0 if avg <= 1.0 else avg

    issued = int(orders.get("issued") or 0)
    done = int(orders.get("done") or 0)

    return {
        **summary,
        "uptime_pct": uptime,
        "mean_health": float(summary.get("mean_health") or 0.0),
        "agency_cost": agency,
        "user_cost": user,
        "rebuild_liability": liability,
        "failed_edges": int(backlog.get("failed_edges") or 0),
        "network_km": network_km,
        "asset_value": float(backlog.get("asset_value") or 0.0),
        "remaining_asset_value": float(backlog.get("remaining_asset_value") or 0.0),
        "orders_issued": issued,
        "orders_done": done,
        "orders_open": issued - done,
        "completion_rate": (done / issued) if issued else 0.0,
        "discount_rate": rate,
        "analysis_years": years,
        "cycle_lcc": float(lcc.get("cycle_lcc") or 0.0),
        "cost_per_km_year": float(lcc.get("cost_per_km_year") or 0.0),
    }


def kpi_series(con: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT step, network_uptime, health_variance, closed_lane_ratio,
               mean_speed_ms, total_delay_s
          FROM kpi_timeseries WHERE run_id = ? ORDER BY step
        """,
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def health_history(con: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    """快照序列（长表：step / edge_id / health）。"""
    rows = con.execute(
        """
        SELECT step, edge_id, health
          FROM edge_health_history WHERE run_id = ? ORDER BY step, edge_id
        """,
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def edge_snapshot(con: sqlite3.Connection) -> list[dict[str, Any]]:
    """当前每条边的状态（最差的排前面）。"""
    rows = con.execute(
        """
        SELECT edge_id, lanes, length_m, health, status,
               closed_lanes, effective_speed_ms
          FROM edge_health ORDER BY health ASC, edge_id
        """
    ).fetchall()
    out = []
    for row in rows:
        item = dict(row)
        item["status_label"] = STATUS_LABELS.get(str(item["status"]), str(item["status"]))
        out.append(item)
    return out


def cost_breakdown(con: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    """台账按类型拆分（含期末续建负债，方便看出"没付的账单"）。"""
    rows = con.execute(
        """
        SELECT cost_type, SUM(amount) AS amount
          FROM cost_ledger WHERE run_id = ?
         GROUP BY cost_type ORDER BY cost_type
        """,
        (run_id,),
    ).fetchall()
    out = [
        {
            "cost_type": str(row["cost_type"]),
            "label": COST_LABELS.get(str(row["cost_type"]), str(row["cost_type"])),
            "amount": float(row["amount"] or 0.0),
            "side": "agency" if str(row["cost_type"]).startswith("agency") else "user",
        }
        for row in rows
    ]
    backlog = repo.renewal_backlog(con)
    liability = float(backlog.get("rebuild_liability") or 0.0)
    if liability > 0:
        out.append(
            {
                "cost_type": "terminal_liability",
                "label": "期末续建负债（未付）",
                "amount": liability,
                "side": "agency",
            }
        )
    return out


def budget_windows(con: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT window_start, window_end, budget_total, spent
          FROM maintenance_budget WHERE run_id = ? ORDER BY window_start
        """,
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def work_orders(
    con: sqlite3.Connection, run_id: str, *, limit: int = 200
) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT order_id, created_step, edge_id, treatment, priority_score,
               cost, duration_s, status, started_step, finished_step,
               health_before, health_after
          FROM work_order WHERE run_id = ?
         ORDER BY created_step, order_id LIMIT ?
        """,
        (run_id, int(limit)),
    ).fetchall()
    return [dict(row) for row in rows]


def failures(con: sqlite3.Connection, run_id: str) -> list[dict[str, Any]]:
    rows = con.execute(
        """
        SELECT step, edge_id, action, health_before, effective_speed_ms,
               displaced_vehicles
          FROM failure_event WHERE run_id = ?
         ORDER BY step, failure_id
        """,
        (run_id,),
    ).fetchall()
    return [dict(row) for row in rows]


def top_risk(
    con: sqlite3.Connection, run_id: str, *, limit: int = 5
) -> list[dict[str, Any]]:
    """题目要求的"未来最可能失效的 Top-5"（`forecast.sql`）。

    注意：ADR-0016 已实测 1,000 步视野不如直接看健康度，这里只作为
    "题目口径查询"的展示，不参与调度。
    """
    try:
        return repo.forecast(con, run_id=run_id, limit=int(limit))
    except sqlite3.OperationalError:
        return []


# ---------------------------------------------------------------------------
# 跨运行对比
# ---------------------------------------------------------------------------
def comparison_rows(runs_dir: str | Path | None = None) -> list[dict[str, Any]]:
    """四臂对比表（只读主实验目录；梯度运行由 `roadpms-compare` 自动跳过）。"""
    from roadpms.analytics.compare import load_runs  # 局部导入，避免模块级耦合

    base = Path(runs_dir) if runs_dir is not None else Path(RUNS_DIR)
    rows = load_runs(base)
    out = []
    for row in rows:
        out.append(
            {
                "run_id": row["run_id"],
                "strategy": row["strategy"],
                "label": STRATEGY_LABELS.get(str(row["strategy"]), str(row["strategy"])),
                "seed": row["seed"],
                "uptime_pct": row["uptime_pct"],
                "failures": row["failures"],
                "repairs_done": row["repairs_done"],
                "agency_cost": row["agency_cost"],
                "rebuild_liability": row["rebuild_liability"],
                "cycle_lcc": row["lcc"],
                "cost_per_km_year": row["lcc_per_km_year"],
            }
        )
    return out
