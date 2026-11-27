"""M7 实验编排：三策略 × 多 seed 跑批，再汇总对比。

P0 阶段 runner 尚未实现，本脚本会以退出码 3 结束并打印缺口；
P2 之后即可直接跑出三种策略的对比表。

用法：
    python -m roadpms.experiments.run_all --steps 43200 --seeds 42 43 44
"""

from __future__ import annotations

import argparse
import sys

from roadpms.cli.compare import main as compare_main
from roadpms.cli.run_sim import main as run_sim_main

STRATEGIES = ("reactive", "uniform", "priority_preventive")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="三策略对比跑批")
    parser.add_argument("--steps", type=int, default=None, help="覆盖总步数（冒烟用）")
    parser.add_argument("--seeds", type=int, nargs="+", default=[42])
    parser.add_argument("--allow-partial", action="store_true",
                        help="某个策略失败时继续跑其余策略")
    args = parser.parse_args(argv)

    failures: list[str] = []
    for strategy in STRATEGIES:
        for seed in args.seeds:
            run_id = f"{strategy}_seed{seed}"
            cli_args = ["--strategy", strategy, "--run-id", run_id]
            if args.steps:
                cli_args += ["--steps", str(args.steps)]
            code = run_sim_main(cli_args)
            if code != 0:
                failures.append(f"{strategy}/seed{seed} → exit {code}")
                if not args.allow_partial:
                    print(f"\n[中止] {strategy} seed={seed} 失败：exit {code}")
                    return code
            # seed 目前由 config 提供；多 seed 需在 P2 支持 --seed 覆盖
    compare_main([])
    if failures:
        print("\n未完成的运行：")
        for item in failures:
            print(f"  - {item}")
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
