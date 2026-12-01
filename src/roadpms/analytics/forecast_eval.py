"""预测命中率评估（P4）。

问题：线性外推（`forecast.sql`）到底比"直接按当前健康度排序"强多少？
如果打不过，就没有理由把 `use_forecast` 接进调度——那只是多一个旋钮。

口径（离线回放，不重跑仿真）：

* `t` 取快照步，每 `stride_steps` 取一个；
* `predicted(t)` = `forecast.sql` 在 `as_of_step=t`、`include_failed=False` 下的 Top-N；
* `actual(t)` = `failure_event` 中 `action='close'` 且 `t < step <= t+horizon` 的边；
* `hit` = 两者交集。

两个预测器用**同一份真值**：

* `forecast` —— 回归外推；
* `lowest_health` —— 当前健康度最低的 N 条（= A2 的排序，ADR-0014 的对照）。

为什么不用 precision 当头条指标：25 条边里每个评估点只挑 5 条，而失效是稀疏事件
（一次 12 h 运行约 10–16 次），precision 天然很低。真正要看的是
**recall@5（失效前有没有进过榜）** 与**提前量**，以及与基线相比的 lift。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from statistics import median

from roadpms.database import repo

_SNAPSHOT_STEPS = """
SELECT DISTINCT step
  FROM edge_health_history
 WHERE run_id = :run_id
   AND step % :stride = 0
 ORDER BY step
"""

# 基线：当前健康度最低的 N 条（排除已失效与在修，与 forecast 的候选集一致）
_LOWEST_HEALTH = """
WITH latest AS (
  SELECT edge_id, health, status,
         ROW_NUMBER() OVER (PARTITION BY edge_id ORDER BY step DESC) AS rn
    FROM edge_health_history
   WHERE run_id = :run_id
     AND step <= :as_of_step
)
SELECT edge_id
  FROM latest
 WHERE rn = 1
   AND health > 0
   AND status <> 'repair'
 ORDER BY health ASC, edge_id ASC
 LIMIT :limit
"""

_ACTUAL_FAILURES = """
SELECT DISTINCT edge_id
  FROM failure_event
 WHERE run_id = :run_id
   AND action = 'close'
   AND step > :as_of_step
   AND step <= :as_of_step_end
 ORDER BY edge_id
"""


@dataclass(frozen=True, slots=True)
class ForecastPoint:
    as_of_step: int
    predicted: tuple[str, ...]
    baseline: tuple[str, ...]
    actual: tuple[str, ...]

    @property
    def hits(self) -> tuple[str, ...]:
        return tuple(edge for edge in self.predicted if edge in self.actual)

    @property
    def baseline_hits(self) -> tuple[str, ...]:
        return tuple(edge for edge in self.baseline if edge in self.actual)


@dataclass(frozen=True, slots=True)
class ForecastScore:
    horizon_steps: int
    limit: int
    points: int
    alert_points: int
    actual_total: int
    predicted_total: int
    hits: int
    baseline_predicted_total: int
    baseline_hits: int
    median_lead_steps: float | None

    @property
    def precision(self) -> float:
        return self.hits / self.predicted_total if self.predicted_total else 0.0

    @property
    def recall(self) -> float:
        return self.hits / self.actual_total if self.actual_total else 0.0

    @property
    def baseline_precision(self) -> float:
        return (
            self.baseline_hits / self.baseline_predicted_total
            if self.baseline_predicted_total
            else 0.0
        )

    @property
    def baseline_recall(self) -> float:
        return self.baseline_hits / self.actual_total if self.actual_total else 0.0


def evaluate_forecast(
    con: sqlite3.Connection,
    run_id: str,
    *,
    horizon_steps: int = 1000,
    k_samples: int = 10,
    limit: int = 5,
    stride_steps: int = 300,
) -> ForecastScore:
    """回放整条 run 的预测，返回命中率与基线对比。"""
    steps = [
        int(row[0])
        for row in con.execute(_SNAPSHOT_STEPS, {"run_id": run_id, "stride": stride_steps})
    ]
    points: list[ForecastPoint] = []
    leads: list[int] = []
    for as_of in steps:
        predicted = tuple(
            str(row["edge_id"])
            for row in repo.forecast(
                con,
                run_id=run_id,
                k_samples=k_samples,
                horizon_steps=horizon_steps,
                limit=limit,
                as_of_step=as_of,
                include_failed=False,
            )
        )
        baseline = tuple(
            str(row[0])
            for row in con.execute(
                _LOWEST_HEALTH, {"run_id": run_id, "as_of_step": as_of, "limit": limit}
            )
        )
        actual = tuple(
            str(row[0])
            for row in con.execute(
                _ACTUAL_FAILURES,
                {"run_id": run_id, "as_of_step": as_of, "as_of_step_end": as_of + horizon_steps},
            )
        )
        points.append(
            ForecastPoint(
                as_of_step=as_of, predicted=predicted, baseline=baseline, actual=actual
            )
        )
        for edge in points[-1].hits:
            close_step = con.execute(
                """
                SELECT MIN(step) FROM failure_event
                 WHERE run_id = ? AND edge_id = ? AND action = 'close'
                   AND step > ? AND step <= ?
                """,
                (run_id, edge, as_of, as_of + horizon_steps),
            ).fetchone()[0]
            if close_step is not None:
                leads.append(int(close_step) - as_of)

    return ForecastScore(
        horizon_steps=horizon_steps,
        limit=limit,
        points=len(points),
        alert_points=sum(1 for point in points if point.predicted),
        actual_total=sum(len(point.actual) for point in points),
        predicted_total=sum(len(point.predicted) for point in points),
        hits=sum(len(point.hits) for point in points),
        baseline_predicted_total=sum(len(point.baseline) for point in points),
        baseline_hits=sum(len(point.baseline_hits) for point in points),
        median_lead_steps=median(leads) if leads else None,
    )
