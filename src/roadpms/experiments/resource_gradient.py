"""P7b 资源梯度：预算与产能同缩放，看「多一倍资源」到底买回什么。

为什么单独一个模块，而不是给 `run_all` 加参数：
`compare.py` 按 **strategy** 聚合，同一策略的多个 seed 会被平均掉。资源梯度里
同一策略有 3 个 scale，如果塞进同一个 `outputs/runs` 再走 `roadpms-compare`，
3 个 scale 会被当成 3 个 seed 平均——表还是那张表，但数字没有意义。

所以梯度自己聚合成 (strategy, scale) 两维，并单独出表/出图。

口径（R-5）：**预算与产能同乘一个系数**。单扫预算曲线是平的（每窗口 4 M，
实测最高 2.8 M），真正绑定的是施工队数。梯度读作"资源规模 ×m"。

用法：
    python -m roadpms.experiments.resource_gradient --scales 0.5 1 2
"""

from __future__ import annotations

import argparse
import shutil
from pathlib import Path

from roadpms.analytics.compare import aggregate_by_strategy, load_run
from roadpms.analytics.plots import line_chart_svg
from roadpms.cli import positive_int, print_table
from roadpms.cli.run_sim import main as run_sim_main
from roadpms.common.paths import RUNS_DIR

# 单独目录：梯度运行与四臂主实验同策略不同资源规模，混在 outputs/runs 里
# 会被 `roadpms-compare` 当成同策略的多个 seed 平均掉（compare.load_runs 也会跳过，
# 但物理隔离更稳）。
GRADIENT_DIR = Path(RUNS_DIR).parent / "gradient"

# A0 与资源无关（budget_multiplier = 0，永远不派工）：只在 scale = 1 跑一次当参考线，
# 每个 scale 都跑一遍是纯浪费，还会让人误以为它随资源变化。
DEFAULT_ARMS = ("reactive", "uniform", "priority_preventive")
ARM_TITLES = {
    "do_nothing": "A0 不养护",
    "reactive": "A1 反应式",
    "uniform": "A2 均匀预防",
    "priority_preventive": "A3 优先级预防",
}
_SUM_FIELDS = (
    "uptime_pct",
    "failures",
    "repairs_done",
    "agency_cost",
    "user_cost",
    "rebuild_liability",
    "lcc",
    "lcc_per_km_year",
)


def run_id_for(strategy: str, seed: int, scale: float) -> str:
    """run_id 带 scale，才能从目录名反查这一跑用的资源规模。"""
    return f"{strategy}_s{seed}_x{scale:g}"


def plan_runs(
    *, strategies: tuple[str, ...], seeds: list[int], scales: list[float]
) -> list[tuple[str, int, float]]:
    """(strategy, seed, scale) 的完整矩阵；A0 只保留 scale = 1。"""
    jobs: list[tuple[str, int, float]] = []
    for strategy in strategies:
        for seed in seeds:
            for scale in scales:
                if strategy == "do_nothing" and scale != 1:
                    continue
                jobs.append((strategy, seed, scale))
    return jobs


def _is_finished(db_path: Path) -> bool:
    if not db_path.exists():
        return False
    import sqlite3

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


def aggregate_gradient(
    runs: list[dict], *, scales: list[float]
) -> list[dict[str, object]]:
    """按 (strategy, scale) 聚合：均值 + seed 数。"""
    buckets: dict[tuple[str, float], list[dict]] = {}
    for run in runs:
        scale = float(run.get("resource_scale", 1.0))
        buckets.setdefault((str(run["strategy"]), scale), []).append(run)

    rows: list[dict[str, object]] = []
    for (strategy, scale), group in buckets.items():
        row: dict[str, object] = {
            "strategy": strategy,
            "scale": scale,
            "n_seeds": len(group),
        }
        for key in _SUM_FIELDS:
            values = [float(item.get(key) or 0.0) for item in group]
            row[key] = sum(values) / len(values) if values else 0.0
        rows.append(row)

    order = {name: index for index, name in enumerate(("do_nothing", *DEFAULT_ARMS))}
    rows.sort(key=lambda r: (order.get(str(r["strategy"]), 99), float(r["scale"])))
    return rows


def to_markdown(rows: list[dict[str, object]]) -> str:
    header = (
        "| 臂 | 资源 × | seeds | 可用率 % | 失效 | 完工 | 局方成本 | "
        "期末负债 | 周期 LCC | $/(km·年) |"
    )
    divider = "|" + "|".join("---" for _ in range(10)) + "|"
    body = []
    for row in rows:
        body.append(
            "| "
            + " | ".join(
                [
                    ARM_TITLES.get(str(row["strategy"]), str(row["strategy"])),
                    f"×{float(row['scale']):g}",
                    str(row["n_seeds"]),
                    f"{float(row['uptime_pct']):.2f}",
                    f"{float(row['failures']):.1f}",
                    f"{float(row['repairs_done']):.1f}",
                    f"{float(row['agency_cost']):,.0f}",
                    f"{float(row['rebuild_liability']):,.0f}",
                    f"{float(row['lcc']):,.0f}",
                    f"{float(row['lcc_per_km_year'] or 0):,.0f}",
                ]
            )
            + " |"
        )
    return "\n".join([header, divider, *body])


def render_html(rows: list[dict[str, object]], out_path: str | Path) -> Path:
    """资源梯度图：x = 资源系数，y = $/(km·年) 与可用率各一张。"""
    by_arm: dict[str, list[dict[str, object]]] = {}
    for row in rows:
        by_arm.setdefault(str(row["strategy"]), []).append(row)

    def series(field: str) -> list[tuple[str, list[tuple[float, float]]]]:
        out = []
        for arm, items in by_arm.items():
            points = [
                (float(item["scale"]), float(item.get(field) or 0.0))
                for item in sorted(items, key=lambda r: float(r["scale"]))
            ]
            out.append((ARM_TITLES.get(arm, arm), points))
        return out

    lcc = line_chart_svg(
        series("lcc_per_km_year"),
        title="年化单位成本 vs 资源规模",
        x_label="资源系数（预算 × 施工队同缩放）",
        y_label="$/(km·年)",
        x_divisor=1.0,
        x_suffix="×",
        digits=0,
    )
    uptime = line_chart_svg(
        series("uptime_pct"),
        title="网络可用率 vs 资源规模",
        x_label="资源系数（预算 × 施工队同缩放）",
        y_label="%",
        x_divisor=1.0,
        x_suffix="×",
        y_min=0.0,
        y_max=100.0,
        digits=1,
    )

    table_rows = [
        {
            "arm": ARM_TITLES.get(str(row["strategy"]), str(row["strategy"])),
            "scale": f"×{float(row['scale']):g}",
            "uptime": f"{float(row['uptime_pct']):.2f}",
            "failures": f"{float(row['failures']):.1f}",
            "agency": f"{float(row['agency_cost']):,.0f}",
            "liability": f"{float(row['rebuild_liability']):,.0f}",
            "lcc": f"{float(row['lcc']):,.0f}",
            "per_km_year": f"{float(row['lcc_per_km_year'] or 0):,.0f}",
        }
        for row in rows
    ]
    head = (
        "<tr><th>臂</th><th>资源</th><th>可用率 %</th><th>失效</th>"
        "<th>局方成本</th><th>期末负债</th><th>周期 LCC</th><th>$/(km·年)</th></tr>"
    )
    body = "".join(
        "<tr>"
        + "".join(f"<td>{row[key]}</td>" for key in (
            "arm", "scale", "uptime", "failures", "agency", "liability", "lcc", "per_km_year"
        ))
        + "</tr>"
        for row in table_rows
    )

    html_text = f"""<!doctype html><html><head><meta charset='utf-8'>
<title>资源梯度（P7b）</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:960px;margin:2rem auto;padding:0 1rem;color:#222}}
table{{border-collapse:collapse;width:100%;font-size:.85rem;margin:.8rem 0}}
th,td{{border:1px solid #e2e2e2;padding:.35rem .55rem;text-align:right}}
th{{background:#f6f7f9;text-align:left}}
td:first-child,th:first-child{{text-align:left}}
figure{{margin:1rem 0}}
figcaption{{font-size:.78rem;color:#666;text-align:center}}
.muted{{color:#777;font-size:.85rem}}
</style></head><body>
<h1>资源梯度：多一倍资源买回什么</h1>
<p class='muted'>预算与施工队同乘系数（单扫预算曲线是平的，见 R-5）。
周期 LCC = 局方 + 用户 + 期末续建负债，CRF(5%, 20 年) 年化（ADR-0017）。</p>
<figure>{lcc}</figure>
<figure>{uptime}</figure>
<h2>明细</h2>
<table><thead>{head}</thead><tbody>{body}</tbody></table>
</body></html>"""

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html_text, encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="P7b 资源梯度跑批（预算 × 产能同缩放）")
    parser.add_argument(
        "--strategies", nargs="+", default=list(DEFAULT_ARMS),
        help="默认不含 do_nothing（它不随资源变化）",
    )
    parser.add_argument("--seeds", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument("--scales", nargs="+", type=float, default=[0.5, 1.0, 2.0])
    parser.add_argument("--steps", type=positive_int, default=None, help="覆盖总步数（冒烟用）")
    parser.add_argument("--runs-dir", default=str(GRADIENT_DIR))
    parser.add_argument("--summary", default=None, help="Markdown 输出路径")
    parser.add_argument("--html", default=None, help="HTML 图表输出路径")
    parser.add_argument("--force", action="store_true", help="重跑已完成的 run")
    parser.add_argument("--allow-partial", action="store_true")
    args = parser.parse_args(argv)

    strategies = tuple(args.strategies)
    if "do_nothing" not in strategies:
        strategies = (*strategies, "do_nothing")  # 参考线
    runs_dir = Path(args.runs_dir)
    jobs = plan_runs(strategies=strategies, seeds=args.seeds, scales=args.scales)

    print(f"资源梯度：{len(jobs)} 次运行（{len(strategies)} 臂 × {len(args.seeds)} seed "
          f"× {len(args.scales)} 档资源）")

    produced: list[str] = []
    failures: list[str] = []
    for strategy, seed, scale in jobs:
        run_id = run_id_for(strategy, seed, scale)
        produced.append(run_id)
        db_path = runs_dir / run_id / "run.db"
        if not args.force and _is_finished(db_path):
            print(f"[skip] {run_id} 已完成")
            continue
        if db_path.exists():
            shutil.rmtree(db_path.parent, ignore_errors=True)

        cli_args = [
            "--strategy", strategy,
            "--seed", str(seed),
            "--run-id", run_id,
            "--db", str(db_path),
            "--resource-scale", str(scale),
        ]
        if args.steps:
            cli_args += ["--steps", str(args.steps)]

        print(f"\n=== {run_id} ===")
        code = run_sim_main(cli_args)
        if code != 0:
            failures.append(f"{run_id} → exit {code}")
            if not args.allow_partial:
                print(f"\n[中止] {run_id} 失败：exit {code}")
                return code

    runs = [
        row
        for run_id in produced
        if (row := load_run(runs_dir / run_id / "run.db")) is not None
    ]
    rows = aggregate_gradient(runs, scales=args.scales)

    print()
    print_table(
        rows,
        [
            ("strategy", "臂"),
            ("scale", "资源×"),
            ("n_seeds", "seeds"),
            ("uptime_pct", "可用率 %"),
            ("failures", "失效"),
            ("repairs_done", "完工"),
            ("agency_cost", "局方成本"),
            ("rebuild_liability", "期末负债"),
            ("lcc", "周期LCC"),
            ("lcc_per_km_year", "$/(km·年)"),
        ],
    )

    if args.summary:
        target = Path(args.summary)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(to_markdown(rows), encoding="utf-8")
        print(f"\nMarkdown 已保存：{target}")
    if args.html:
        print(f"图表已保存：{render_html(rows, args.html)}")

    if failures:
        print("\n未完成的运行：")
        for item in failures:
            print(f"  - {item}")
        return 3
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
