"""roadpms-forecast —— 查询「未来 N 步最可能失效的边」（纯 SQL）+ 命中率回放。"""

from __future__ import annotations

import argparse
import json
import sqlite3

from roadpms.analytics.forecast_eval import evaluate_forecast
from roadpms.cli import latest_db, print_table
from roadpms.database import repo
from roadpms.database.connection import connect


def _print_evaluation(con, run_id: str, args) -> None:
    score = evaluate_forecast(
        con,
        run_id,
        horizon_steps=args.horizon or int(repo.get_param(con, "forecast_horizon_steps", 1000)),
        k_samples=args.k or int(repo.get_param(con, "forecast_k_samples", 10)),
        limit=args.limit,
        stride_steps=args.stride,
    )
    lead = "-" if score.median_lead_steps is None else f"{score.median_lead_steps:.0f} 步"
    print(
        f"预测命中率 · {run_id} · 视野 {score.horizon_steps} 步 · "
        f"Top-{score.limit} · 每 {args.stride} 步评估"
    )
    print(
        f"  评估点 {score.points}（有预警 {score.alert_points}）· "
        f"实际失效 {score.actual_total} 点·次（同一次失效会在多个评估点出现）"
    )
    print(
        f"  回归外推   P={score.precision * 100:5.1f}%  R={score.recall * 100:5.1f}%  "
        f"命中 {score.hits}/{score.predicted_total}"
    )
    print(
        f"  按健康度   P={score.baseline_precision * 100:5.1f}%  "
        f"R={score.baseline_recall * 100:5.1f}%  "
        f"命中 {score.baseline_hits}/{score.baseline_predicted_total}"
    )
    print(f"  提前量中位数 {lead}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roadpms-forecast", description="回归外推 Top-N 风险边（forecast.sql）"
    )
    parser.add_argument("db", nargs="?", default=None, help="run.db 路径（默认最新一次运行）")
    parser.add_argument("--horizon", type=int, default=None, help="预测视野（步）")
    parser.add_argument("--k", type=int, default=None, help="回归使用的快照数")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    parser.add_argument(
        "--evaluate", action="store_true", help="回放整条 run，算命中率与基线对比"
    )
    parser.add_argument("--stride", type=int, default=300, help="评估步长（步）")
    args = parser.parse_args(argv)

    db_path = latest_db(args.db)
    con = connect(db_path, readonly=True)
    try:
        run_id = repo.latest_run(con)
        if run_id is None:
            print("数据库里没有运行记录。")
            return 2
        if args.evaluate:
            _print_evaluation(con, run_id, args)
            return 0
        rows = repo.forecast(
            con, k_samples=args.k, horizon_steps=args.horizon, limit=args.limit
        )
    except sqlite3.OperationalError as exc:
        print(f"数据库结构不完整（{exc}）。先运行：python -m roadpms.database.migrate --db {db_path}")
        return 2
    finally:
        con.close()

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0

    print(f"Top {args.limit} 风险边 · {db_path}")
    print_table(
        rows,
        [
            ("edge_id", "edge"),
            ("asset_type", "type"),
            ("risk_kind", "类型"),
            ("health", "health"),
            ("health_per_step", "dh/step"),
            ("assumed_loss_per_min", "dh/min"),
            ("rate_source", "速率来源"),
            ("steps_to_failure", "剩余步数"),
            ("passes", "累计过边"),
        ],
        empty="（暂无风险边：历史不足、健康度上升或全部高于视野）",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
