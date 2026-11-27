"""SQLite 连接工厂。

一次运行一个 DB 文件；开启 WAL 以支持「仿真主循环写 + 分析进程读」。
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path


def connect(db_path: str | Path, *, readonly: bool = False, timeout: float = 5.0) -> sqlite3.Connection:
    path = Path(db_path)
    if readonly:
        if not path.exists():
            raise FileNotFoundError(f"数据库不存在：{path}")
        con = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=timeout)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path, timeout=timeout)
        con.execute("PRAGMA journal_mode = WAL")
        con.execute("PRAGMA synchronous = NORMAL")

    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 5000")
    return con


@contextmanager
def transactional(con: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """显式事务；异常时回滚，避免半截状态污染 edge_health。"""
    try:
        yield con
    except Exception:
        con.rollback()
        raise
    else:
        con.commit()


def has_table(con: sqlite3.Connection, name: str) -> bool:
    row = con.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)
    ).fetchone()
    return row is not None
