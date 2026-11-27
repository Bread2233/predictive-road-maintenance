"""roadpms-report —— 生成单次运行的 HTML 报告。"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.analytics.report import render_run_report
from roadpms.cli import latest_db
from roadpms.database.connection import connect


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roadpms-report", description="生成 HTML 运行报告")
    parser.add_argument("db", nargs="?", default=None)
    parser.add_argument("--out", default=None, help="默认写到 run.db 同目录的 report.html")
    args = parser.parse_args(argv)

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
