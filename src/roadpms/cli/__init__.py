"""CLI 公共工具：配置装载、DB 定位、表格打印。"""

from __future__ import annotations

import argparse
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from roadpms.common.config import Config, load_config, load_strategy
from roadpms.common.paths import RUNS_DIR

DOMAIN_CONFIGS = ("config/damage_model.yaml", "config/maintenance.yaml")


def load_bundle(
    *,
    scenario: str = "config/scenario.yaml",
    strategy: str | None = None,
    overrides: Mapping[str, Any] | None = None,
) -> Config:
    """载入场景 + 损伤模型 + 养护策略（后两者为域配置）。"""
    config = load_config(scenario, *DOMAIN_CONFIGS, overrides=overrides)
    if strategy:
        config = config.merge({"policy": load_strategy(strategy).to_dict()})
    return config


def latest_db(explicit: str | None = None) -> Path:
    if explicit:
        path = Path(explicit)
        if not path.exists():
            raise SystemExit(f"数据库不存在：{path}")
        return path
    if RUNS_DIR.exists():
        candidates = sorted(
            RUNS_DIR.glob("*/run.db"), key=lambda p: p.stat().st_mtime, reverse=True
        )
        if candidates:
            return candidates[0]
    raise SystemExit("没有找到任何 run.db。先运行 roadpms-sim，或用 --db 指定路径。")


def _cell(value: Any) -> str:
    if value is None:
        return "-"
    if isinstance(value, float):
        if value == 0:
            return "0"
        # 成本量级（1e6 以上）用千分位，避免 5.401e+07 这种不可读的科学计数法。
        if abs(value) >= 1e6:
            return f"{value:,.0f}"
        if abs(value) >= 1000:
            return f"{value:,.1f}"
        if abs(value) < 0.001:
            return f"{value:.4g}"
        return f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value)


def print_table(
    rows: Sequence[Mapping[str, Any]],
    columns: Sequence[tuple[str, str]],
    *,
    empty: str = "（无数据）",
) -> None:
    if not rows:
        print(empty)
        return
    header = [title for _, title in columns]
    body = [[_cell(row.get(key)) for key, _ in columns] for row in rows]
    widths = [max(len(header[i]), *(len(line[i]) for line in body)) for i in range(len(header))]
    header_line = "  ".join(title.ljust(widths[i]) for i, title in enumerate(header))
    print(header_line)
    print("-" * len(header_line))
    for line in body:
        print("  ".join(cell.ljust(widths[i]) for i, cell in enumerate(line)))


def positive_int(text: str) -> int:
    value = int(text)
    if value <= 0:
        raise argparse.ArgumentTypeError("必须为正整数")
    return value
