"""M7 实验编排：四臂 × 多 seed 跑批，再汇总对比（ADR-0008）。

臂：
    do_nothing           零养护（参考基线）
    reactive             坏了才修
    uniform              预防性、流量盲
    priority_preventive  预防性、收益/成本排序

特性：
* 断点续跑：已完成（finished_at 非空）的 run 自动跳过，除非 --force
* 同一 seed 贯穿所有臂 → 配对差值可消掉车流随机性
* 结束后自动生成 Markdown 对比表

⚠️ 依赖：必须先完成伤害系数校准（.agent/OPEN.md#O-1），
   否则没有任何边会失效，四个臂的曲线会完全重合。

用法：
    python -m roadpms.experiments.run_all --steps 43200 --seeds 42 43 44
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
from pathlib import Path

from roadpms.analytics.compare import (
    ARMS,
    aggregate_by_strategy,
    compare_arms,
    load_runs,
    to_markdown,
)
from roadpms.cli import positive_int
from roadpms.cli.compare import main as compare_main
from roadpms.cli.run_sim import main as run_sim_main
from roadpms.common.paths import RUNS_DIR


def _is_finished(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    try:
        con = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro", uri=True)
    except sqlite3.DatabaseError:
        return False
    try:
        row = con.execute(
            "SELECT finished_at FROM sim_run ORDER BY started_at DESC LIMIT 1"
        ).fetchone()
    except sqlite3.OperationalError:
        return False
    finally:
        con.close()
    return bool(row and row[0])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="四臂对比跑批")
    parser.add_argument("--strategies", nargs="+", default=list(ARMS), choices=list(ARMS))
    parser.add_argument("--seeds", nargs="+", type=int, default=[42])
    parser.add_argument("--steps", type=positive_int, default=None, help="覆盖总步数（冒烟用）")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--reference", default="do_nothing")
    parser.add_argument("--summary", default=None, help="Markdown 汇总输出路径")
    parser.add_argument("--force", action="store_true", help="重跑已完成的 run")
    parser.add_argument("--allow-partial", action="store_true", help="某个臂失败时继续")
    args = parser.parse_args(argv)

    runs_dir = Path(args.runs_dir)
    failures: list[str] = []
    produced: list[str] = []

    for strategy in args.strategies:
        for seed in args.seeds:
            run_id = f"{strategy}_s{seed}"
            produced.append(run_id)
            db_path = runs_dir / run_id / "run.db"
            if not args.force and _is_finished(db_path):
                print(f"[skip] {run_id} 已完成")
                continue
            if db_path.exists():
                # 旧库必须删掉：sim_run.run_id 是主键，往旧库里重跑会 UNIQUE 冲突
                shutil.rmtree(db_path.parent, ignore_errors=True)

            cli_args = [
                "--strategy", strategy,
                "--seed", str(seed),
                "--run-id", run_id,
                "--db", str(db_path),
            ]
            if args.steps:
                cli_args += ["--steps", str(args.steps)]

            code = run_sim_main(cli_args)
            if code != 0:
                failures.append(f"{run_id} → exit {code}")
                if not args.allow_partial:
                    print(f"\n[中止] {run_id} 失败：exit {code}")
                    return code

    rows = compare_arms(
        aggregate_by_strategy(load_runs(runs_dir, run_ids=produced)),
        reference=args.reference,
    )
    compare_main(
        [
            "--runs-dir", str(runs_dir),
            "--reference", args.reference,
            "--run-ids", *produced,
        ]
    )

    if args.summary and rows:
        target = Path(args.summary)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(to_markdown(rows), encoding="utf-8")
        print(f"\n汇总表已保存：{target}")

    if failures:
        print("\n未完成的运行：")
        for item in failures:
            print(f"  - {item}")
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
