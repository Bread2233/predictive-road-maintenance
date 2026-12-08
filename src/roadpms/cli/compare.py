"""roadpms-compare —— 四臂对比（do_nothing 为参考基线）。

输出：策略级聚合表 + 相对基线的差值；可另存 Markdown / CSV 直接贴进报告。
"""

from __future__ import annotations

import argparse
from pathlib import Path

from roadpms.analytics.compare import (
    aggregate_by_strategy,
    compare_arms,
    load_runs,
    to_csv,
    to_markdown,
)
from roadpms.cli import print_table
from roadpms.common.paths import RUNS_DIR


def _crf(rate: float, years: float) -> float:
    if years <= 0:
        return 0.0
    if rate == 0:
        return 1.0 / years
    return rate * (1.0 + rate) ** years / ((1.0 + rate) ** years - 1.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="roadpms-compare", description="四臂对比（相对 do_nothing）")
    parser.add_argument("--runs-dir", default=str(RUNS_DIR))
    parser.add_argument("--reference", default="do_nothing", help="参考臂（默认 do_nothing）")
    parser.add_argument("--markdown", default=None, help="另存 Markdown 表格")
    parser.add_argument("--csv", default=None, help="另存 CSV")
    parser.add_argument("--by-run", action="store_true", help="按单次运行列出（不聚合 seed）")
    parser.add_argument(
        "--run-ids", nargs="+", default=None, help="只对比这些 run（默认：目录下全部）"
    )
    args = parser.parse_args(argv)

    runs = load_runs(args.runs_dir, run_ids=args.run_ids)
    if not runs:
        print("（还没有可对比的运行结果，先跑 roadpms-sim 或 experiments.run_all）")
        return 0

    rows = runs if args.by_run else aggregate_by_strategy(runs)
    rows = compare_arms(rows, reference=args.reference)

    print(f"对比 {len(rows)} 行（参考臂：{args.reference}）")
    print_table(
        rows,
        [
            ("strategy", "策略"),
            ("n_seeds", "seeds"),
            ("uptime_pct", "可用率%"),
            ("uptime_vkt_pct", "车公里可用率%"),
            ("health_variance", "健康方差"),
            ("failures", "失效"),
            ("repairs_done", "工单"),
            ("agency_cost", "局方成本"),
            ("user_cost", "用户成本"),
            ("rebuild_liability", "期末负债"),
            ("lcc", "周期LCC"),
            ("lcc_per_km_year", "$/(km·年)"),
            ("d_uptime_pp", "Δ可用率pp"),
            ("d_uptime_vkt_pp", "Δ车公里pp"),
            ("d_lcc", "Δ周期LCC"),
            ("benefit_per_extra_agency_dollar", "每多花1元省"),
        ],
    )

    if args.by_run:
        for row in rows:
            rate = row.get("discount_rate")
            years = row.get("analysis_years")
            if rate is not None and years is not None:
                print(
                    f"\n[r{float(rate):.1%} × {float(years):.0f} 年 · "
                    f"折现系数 CRF={_crf(float(rate), float(years)):.5f}] "
                    f"周期 LCC = 局方 + 用户 + 期末续建负债"
                )
                break

    if args.reference not in {row["strategy"] for row in rows}:
        print(f"\n[warn] 参考臂 {args.reference!r} 不在结果里，差值列留空。")

    if args.markdown:
        target = Path(args.markdown)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(to_markdown(rows), encoding="utf-8")
        print(f"\nMarkdown 已保存：{target}")
    if args.csv:
        print(f"CSV 已保存：{to_csv(rows, args.csv)}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
