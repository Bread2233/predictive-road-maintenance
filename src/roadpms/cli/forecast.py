"""roadpms-forecast —— 查询「未来 N 步最可能失效的边」（纯 SQL）。"""

from __future__ import annotations

import argparse
import json
import sqlite3

from roadpms.cli import latest_db, print_table
from roadpms.database import repo
from roadpms.database.connection import connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roadpms-forecast", description="回归外推 Top-N 风险边（forecast.sql）"
    )
    parser.add_argument("db", nargs="?", default=None, help="run.db 路径（默认最新一次运行）")
    parser.add_argument("--horizon", type=int, default=None, help="预测视野（步）")
    parser.add_argument("--k", type=int, default=None, help="回归使用的快照数")
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    db_path = latest_db(args.db)
    con = connect(db_path, readonly=True)
    try:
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
            ("health", "health"),
            ("health_per_step", "dh/step"),
            ("health_loss_per_min", "dh/min"),
            ("steps_to_failure", "剩余步数"),
            ("passes", "累计过边"),
        ],
        empty="（暂无风险边：历史不足、健康度上升或全部高于视野）",
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
