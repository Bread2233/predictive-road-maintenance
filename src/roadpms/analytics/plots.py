"""内联 SVG 图表（零依赖，直接嵌进 HTML 报告）。

为什么不用 matplotlib：
1. 报告是交付物，评审打开 `report.html` 就该看到图，不该先 `pip install -e .[report]`；
2. 内联 SVG 是文本，可 diff、可测试、CI 里不需要图形后端；
3. 我们只需要柱状图 / 堆叠柱 / 折线三种，手写比引入 30 MB 依赖更划算。

所有函数返回完整 `<svg>...</svg>` 字符串，坐标已算好，不含脚本。
"""

from __future__ import annotations

import math
from collections.abc import Sequence

_PALETTE = (
    "#2f6f9f",
    "#c0504d",
    "#4f9d69",
    "#d08c2a",
    "#7a5ea8",
    "#5a5a5a",
)

_PAD_L, _PAD_R, _PAD_T, _PAD_B = 64, 18, 42, 52


def _esc(text: object) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _nice_max(value: float) -> float:
    if value <= 0:
        return 1.0
    exponent = math.floor(math.log10(value))
    base = 10.0**exponent
    # 刻度要细一点：只有 1/2/5/10 的话，56 会被画到 100 的轴上，柱子只剩半高。
    for multiple in (1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0):
        if value <= multiple * base:
            return multiple * base
    return 10.0 * base


def _fmt(value: float, digits: int = 0) -> str:
    if digits <= 0:
        return f"{value:,.0f}"
    return f"{value:,.{digits}f}"


def _axes(
    parts: list[str],
    *,
    left: float,
    top: float,
    width: float,
    height: float,
    y_max: float,
    ticks: int = 5,
    digits: int = 0,
) -> None:
    """画 y 轴刻度线与标签（x 轴由调用方画）。"""
    parts.append(
        f"<line x1='{left:.1f}' y1='{top:.1f}' x2='{left:.1f}' y2='{top + height:.1f}' "
        "stroke='#888' stroke-width='1'/>"
    )
    for i in range(ticks + 1):
        value = y_max * i / ticks
        y = top + height - height * i / ticks
        parts.append(
            f"<line x1='{left:.1f}' y1='{y:.1f}' x2='{left + width:.1f}' y2='{y:.1f}' "
            "stroke='#e6e6e6' stroke-width='1'/>"
        )
        parts.append(
            f"<text x='{left - 8:.1f}' y='{y + 4:.1f}' text-anchor='end' "
            f"font-size='11' fill='#555'>{_fmt(value, digits)}</text>"
        )


def _text_width(text: str, font_size: float = 11.0) -> float:
    """粗略估宽：CJK 按 1 em，ASCII 按 0.56 em（图例排版用）。"""
    return sum(font_size * (1.0 if ord(ch) > 0x2E80 else 0.56) for ch in text)


def _legend(parts: list[str], labels: Sequence[str], *, x: float, y: float) -> None:
    cursor = x
    for index, label in enumerate(labels):
        color = _PALETTE[index % len(_PALETTE)]
        parts.append(
            f"<rect x='{cursor:.1f}' y='{y - 9:.1f}' width='11' height='11' "
            f"fill='{color}' rx='2'/>"
        )
        parts.append(
            f"<text x='{cursor + 16:.1f}' y='{y:.1f}' font-size='11' fill='#333'>{_esc(label)}</text>"
        )
        cursor += 16 + _text_width(label) + 18
    parts.append("")


def _title(parts: list[str], title: str, *, width: float) -> None:
    if title:
        parts.append(
            f"<text x='{width / 2:.1f}' y='18' text-anchor='middle' font-size='13' "
            f"font-weight='600' fill='#222'>{_esc(title)}</text>"
        )


def _wrap(parts: list[str], width: int, height: int) -> str:
    return (
        f"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 {width} {height}' "
        f"width='100%' height='auto' role='img'>"
        + "".join(parts)
        + "</svg>"
    )


def bar_chart_svg(
    categories: Sequence[str],
    series: Sequence[tuple[str, Sequence[float]]],
    *,
    title: str = "",
    y_label: str = "",
    width: int = 760,
    height: int = 320,
    digits: int = 0,
    label_bars: bool = True,
) -> str:
    """分组柱状图：``series`` 里每个 (标签, 值列表) 画一种颜色。"""
    parts: list[str] = []
    _title(parts, title, width=width)
    _legend(parts, [label for label, _ in series], x=_PAD_L, y=36)

    plot_w = width - _PAD_L - _PAD_R
    plot_h = height - _PAD_T - _PAD_B
    values = [v for _, vals in series for v in vals]
    y_max = _nice_max(max(values) if values else 1.0)

    _axes(parts, left=_PAD_L, top=_PAD_T, width=plot_w, height=plot_h, y_max=y_max, digits=digits)
    if y_label:
        parts.append(
            f"<text x='14' y='{_PAD_T + plot_h / 2:.1f}' font-size='11' fill='#555' "
            f"transform='rotate(-90 14 {_PAD_T + plot_h / 2:.1f})' text-anchor='middle'>"
            f"{_esc(y_label)}</text>"
        )

    group_w = plot_w / max(len(categories), 1)
    bar_w = group_w * 0.78 / max(len(series), 1)
    for gi, category in enumerate(categories):
        group_x = _PAD_L + gi * group_w + group_w * 0.11
        for si, (_, vals) in enumerate(series):
            value = float(vals[gi]) if gi < len(vals) else 0.0
            h = plot_h * value / y_max if y_max else 0.0
            x = group_x + si * bar_w
            y = _PAD_T + plot_h - h
            parts.append(
                f"<rect x='{x:.1f}' y='{y:.1f}' width='{bar_w - 2:.1f}' height='{h:.1f}' "
                f"fill='{_PALETTE[si % len(_PALETTE)]}' rx='2'/>"
            )
            if label_bars and value > 0:
                parts.append(
                    f"<text x='{x + bar_w / 2:.1f}' y='{y - 4:.1f}' text-anchor='middle' "
                    f"font-size='10' fill='#333'>{_fmt(value, digits)}</text>"
                )
        parts.append(
            f"<text x='{_PAD_L + gi * group_w + group_w / 2:.1f}' y='{_PAD_T + plot_h + 18:.1f}' "
            f"text-anchor='middle' font-size='11' fill='#333'>{_esc(category)}</text>"
        )
    return _wrap(parts, width, height)


def stacked_bar_svg(
    categories: Sequence[str],
    segments: Sequence[tuple[str, Sequence[float]]],
    *,
    title: str = "",
    y_label: str = "",
    width: int = 760,
    height: int = 340,
    digits: int = 0,
) -> str:
    """堆叠柱：用来拆 LCC（局方 / 用户 / 期末负债）。"""
    parts: list[str] = []
    _title(parts, title, width=width)
    _legend(parts, [label for label, _ in segments], x=_PAD_L, y=36)

    plot_w = width - _PAD_L - _PAD_R
    plot_h = height - _PAD_T - _PAD_B
    totals = [
        sum(float(seg[1][i]) if i < len(seg[1]) else 0.0 for seg in segments)
        for i in range(len(categories))
    ]
    y_max = _nice_max(max(totals) if totals else 1.0)
    _axes(parts, left=_PAD_L, top=_PAD_T, width=plot_w, height=plot_h, y_max=y_max, digits=digits)
    if y_label:
        parts.append(
            f"<text x='14' y='{_PAD_T + plot_h / 2:.1f}' font-size='11' fill='#555' "
            f"transform='rotate(-90 14 {_PAD_T + plot_h / 2:.1f})' text-anchor='middle'>"
            f"{_esc(y_label)}</text>"
        )

    group_w = plot_w / max(len(categories), 1)
    bar_w = group_w * 0.55
    for gi, category in enumerate(categories):
        x = _PAD_L + gi * group_w + (group_w - bar_w) / 2
        cursor = _PAD_T + plot_h
        for si, (_, vals) in enumerate(segments):
            value = float(vals[gi]) if gi < len(vals) else 0.0
            h = plot_h * value / y_max if y_max else 0.0
            cursor -= h
            parts.append(
                f"<rect x='{x:.1f}' y='{cursor:.1f}' width='{bar_w:.1f}' height='{h:.1f}' "
                f"fill='{_PALETTE[si % len(_PALETTE)]}'/>"
            )
        parts.append(
            f"<text x='{x + bar_w / 2:.1f}' y='{cursor - 5:.1f}' text-anchor='middle' "
            f"font-size='10' fill='#333'>{_fmt(totals[gi], digits)}</text>"
        )
        parts.append(
            f"<text x='{_PAD_L + gi * group_w + group_w / 2:.1f}' y='{_PAD_T + plot_h + 18:.1f}' "
            f"text-anchor='middle' font-size='11' fill='#333'>{_esc(category)}</text>"
        )
    return _wrap(parts, width, height)


def line_chart_svg(
    series: Sequence[tuple[str, Sequence[tuple[float, float]]]],
    *,
    title: str = "",
    x_label: str = "",
    y_label: str = "",
    width: int = 760,
    height: int = 320,
    y_min: float | None = None,
    y_max: float | None = None,
    x_divisor: float = 3600.0,
    x_suffix: str = "h",
    digits: int = 0,
) -> str:
    """折线图：``series`` = [(标签, [(x, y), ...])]。x 默认按 3600 折成小时。"""
    parts: list[str] = []
    _title(parts, title, width=width)
    _legend(parts, [label for label, _ in series], x=_PAD_L, y=36)

    plot_w = width - _PAD_L - _PAD_R
    plot_h = height - _PAD_T - _PAD_B
    xs = [x for _, pts in series for x, _ in pts]
    ys = [y for _, pts in series for _, y in pts]
    x_max = max(xs) if xs else 1.0
    # 空序列要能渲染（报告里某臂缺时间序列时不能整页 500）
    top = y_max if y_max is not None else (_nice_max(max(ys)) if ys else 1.0)
    bottom = 0.0 if y_min is None else y_min
    span = max(top - bottom, 1e-9)

    _axes(
        parts,
        left=_PAD_L,
        top=_PAD_T,
        width=plot_w,
        height=plot_h,
        y_max=top - bottom,
        digits=digits,
    )
    if y_label:
        parts.append(
            f"<text x='14' y='{_PAD_T + plot_h / 2:.1f}' font-size='11' fill='#555' "
            f"transform='rotate(-90 14 {_PAD_T + plot_h / 2:.1f})' text-anchor='middle'>"
            f"{_esc(y_label)}</text>"
        )
    if x_label:
        parts.append(
            f"<text x='{_PAD_L + plot_w / 2:.1f}' y='{height - 8}' text-anchor='middle' "
            f"font-size='11' fill='#555'>{_esc(x_label)}</text>"
        )

    for index, (_, points) in enumerate(series):
        coords = []
        for x, y in points:
            px = _PAD_L + plot_w * (float(x) / x_max if x_max else 0.0)
            py = _PAD_T + plot_h - plot_h * (float(y) - bottom) / span
            coords.append(f"{px:.1f},{py:.1f}")
        if len(coords) >= 2:
            parts.append(
                f"<polyline points='{' '.join(coords)}' fill='none' "
                f"stroke='{_PALETTE[index % len(_PALETTE)]}' stroke-width='2'/>"
            )

    # x 轴刻度
    for i in range(6):
        x_value = x_max * i / 5
        px = _PAD_L + plot_w * i / 5
        parts.append(
            f"<line x1='{px:.1f}' y1='{_PAD_T + plot_h:.1f}' x2='{px:.1f}' "
            f"y2='{_PAD_T + plot_h + 4:.1f}' stroke='#888'/>"
        )
        parts.append(
            f"<text x='{px:.1f}' y='{_PAD_T + plot_h + 18:.1f}' text-anchor='middle' "
            f"font-size='11' fill='#555'>{x_value / x_divisor:.1f}{_esc(x_suffix)}</text>"
        )
    return _wrap(parts, width, height)
