"""roadpms-compare —— 三种养护策略的结果对比（读每个 run.db 的 v_run_summary）。"""

from __future__ import annotations

import argparse
import csv
import sqlite3
from pathlib import Path

from roadpms.cli import print_table
from roadpms.common.paths import RUNS_DIR
from roadpms.database import repo
from roadpms.database.connection import connect

_COLUMNS = [
    ("strategy", "strategy"),
    ("run_id", "run"),
    ("passages", "过边"),
    ("failures", "失效"),
    ("repairs_done", "工单"),
    ("agency_cost", "局方成本"),
    ("user_cost", "用户成本"),
    ("mean_health", "平均健康"),
]


def collect_runs(runs_dir: Path) -> list[dict]:
    rows: list[dict] = []
    for db_path in sorted(runs_dir.glob("*/run.db")):
        try:
            con = connect(db_path, readonly=True)
        except sqlite3.DatabaseError:
            continue
        try:
            summary = repo.run_summary(con)
        except sqlite3.OperationalError:
            summary = []
        finally:
            con.close()
        if summary:
            row = summary[0]
            row.setdefault("strategy", db_path.parent.name)
            rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roadpms-compare", description="多策略结果对比")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--csv", default=None, help="另存为 CSV")
    args = parser.parse_args(argv)

    rows = collect_runs(Path(args.runs_dir))
    print(f"策略对比（{len(rows)} 次运行）")
    print_table(rows, _COLUMNS, empty="（还没有运行结果，先跑 roadpms-sim）")

    if args.csv and rows:
        target = Path(args.csv)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=[key for key, _ in _COLUMNS])
            writer.writeheader()
            for row in rows:
                writer.writerow({key: row.get(key) for key, _ in _COLUMNS})
        print(f"\nCSV 已保存：{target}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
