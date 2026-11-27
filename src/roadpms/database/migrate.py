"""迁移：按文件名顺序执行 ``sql/NNN_*.sql``，已执行的记录在 schema_migrations。

幂等（可重复运行）。用法：
    python -m roadpms.database.migrate --db outputs/runs/dev/run.db
"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.common.paths import RUNS_DIR, SQL_DIR
from roadpms.database.connection import connect


def _already_applied(con, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
    ).fetchone()
    if row is None:
        return False
    return (
        con.execute("SELECT 1 FROM schema_migrations WHERE name = ?", (name,)).fetchone()
        is not None
    )


def apply_migrations(db_path: str | Path, *, sql_dir: str | Path = SQL_DIR) -> list[str]:
    """返回本次实际执行的迁移文件名（不含 .sql）。"""
    con = connect(db_path)
    applied: list[str] = []
    try:
        for script in sorted(Path(sql_dir).glob("[0-9][0-9][0-9]_*.sql")):
            name = script.stem
            if _already_applied(con, name):
                continue
            con.executescript(script.read_text(encoding="utf-8"))
            from roadpms.database.repo import utcnow  # 局部导入，避免循环

            con.execute(
                "INSERT OR REPLACE INTO schema_migrations (name, applied_at) VALUES (?, ?)",
                (name, utcnow()),
            )
            con.commit()
            applied.append(name)
    finally:
        con.close()
    return applied


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="建立/升级 SQLite schema")
    parser.add_argument("--db", default=str(RUNS_DIR / "dev" / "run.db"))
    parser.add_argument("--sql-dir", default=str(SQL_DIR))
    args = parser.parse_args(argv)

    applied = apply_migrations(args.db, sql_dir=args.sql_dir)
    con = connect(args.db, readonly=True)
    try:
        tables = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'"
        ).fetchone()[0]
        views = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'view'"
        ).fetchone()[0]
        triggers = con.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type = 'trigger'"
        ).fetchone()[0]
    finally:
        con.close()

    print(f"DB      : {Path(args.db).resolve()}")
    print(f"applied : {', '.join(applied) if applied else '（无，已是最新）'}")
    print(f"objects : {tables} tables / {views} views / {triggers} triggers")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
