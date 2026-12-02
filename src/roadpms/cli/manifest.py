"""roadpms-manifest —— 为已有的 run.db 补写 / 刷新 `manifest.json`。

新运行由 `SimulationRunner` 在 `finish_run` 之后自动写。但历史运行（以及任何在
加这个功能之前跑出来的结果）没有 manifest，补写不必重跑仿真：manifest 的内容
全部从 DB 读（`sim_run` / `v_run_summary` / `backlog.sql`）。

用法：
    python -m roadpms.cli.manifest --all
    python -m roadpms.cli.manifest outputs/runs/uniform_s42/run.db
"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.common.paths import RUNS_DIR
from roadpms.database.connection import connect
from roadpms.simulation.manifest import build_manifest, write_manifest


def _targets(paths: list[str], *, include_all: bool) -> list[Path]:
    if include_all:
        roots = [Path(RUNS_DIR), Path(RUNS_DIR).parent / "gradient"]
        found: list[Path] = []
        for root in roots:
            if root.exists():
                found.extend(sorted(root.glob("*/run.db")))
        return found
    out: list[Path] = []
    for item in paths:
        path = Path(item)
        if path.is_dir():
            out.append(path / "run.db")
        else:
            out.append(path)
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roadpms-manifest", description="补写 manifest.json")
    parser.add_argument("db", nargs="*", help="run.db 路径或 run 目录")
    parser.add_argument("--all", action="store_true", help="扫描 outputs/runs 与 outputs/gradient")
    args = parser.parse_args(argv)

    targets = _targets(args.db, include_all=args.all)
    if not targets:
        parser.error("没有目标：给 run.db 路径，或用 --all")

    written = 0
    skipped = 0
    for db_path in targets:
        if not db_path.exists():
            print(f"[skip] 不存在：{db_path}")
            skipped += 1
            continue
        con = connect(db_path, readonly=True)
        try:
            row = con.execute(
                "SELECT run_id FROM sim_run ORDER BY started_at DESC LIMIT 1"
            ).fetchone()
            if row is None:
                print(f"[skip] 没有 sim_run：{db_path}")
                skipped += 1
                continue
            manifest = build_manifest(con, str(row["run_id"]))
        finally:
            con.close()
        target = write_manifest(db_path.parent / "manifest.json", manifest)
        print(f"[ok] {target}")
        written += 1

    print(f"\n完成：{written} 个 manifest，{skipped} 个跳过")
    return 0 if written else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
