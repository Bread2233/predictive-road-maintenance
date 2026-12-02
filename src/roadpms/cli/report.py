"""roadpms-report —— 生成单次运行的 HTML 报告，或四臂对比页（--compare）。"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.analytics.report import render_comparison_report, render_run_report
from roadpms.cli import latest_db
from roadpms.common.paths import RUNS_DIR
from roadpms.database.connection import connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roadpms-report", description="生成 HTML 报告")
    parser.add_argument("db", nargs="?", default=None, help="单次运行报告：run.db 路径")
    parser.add_argument("--out", default=None, help="输出路径")
    parser.add_argument(
        "--compare", action="store_true", help="生成四臂对比页（表 + 内联 SVG + 一页结论）"
    )
    parser.add_argument("--runs-dir", default=str(RUNS_DIR), help="对比模式：run.db 所在目录")
    parser.add_argument("--reference", default="do_nothing", help="对比模式：参考臂")
    parser.add_argument("--run-ids", nargs="+", default=None, help="对比模式：只取这些 run")
    args = parser.parse_args(argv)

    if args.compare:
        out_path = (
            Path(args.out) if args.out else Path(args.runs_dir).parent / "comparison.html"
        )
        target = render_comparison_report(
            args.runs_dir,
            out_path,
            reference=args.reference,
            run_ids=args.run_ids,
        )
        print(f"对比报告已生成：{target}")
        return 0

    db_path = latest_db(args.db)
    out_path = Path(args.out) if args.out else db_path.parent / "report.html"

    con = connect(db_path, readonly=True)
    try:
        target = render_run_report(con, out_path)
    finally:
        con.close()

    print(f"报告已生成：{target}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
