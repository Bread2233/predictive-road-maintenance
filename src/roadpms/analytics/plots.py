"""绘图（P5 实现，matplotlib 是可选依赖）。"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path


def plot_health_timeline(
    samples: Sequence[Mapping[str, float]], out_path: str | Path, *, title: str = "Edge health"
) -> Path:
    """健康度随时间的曲线（均值 + 分位带）。"""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError as exc:  # pragma: no cover - 可选依赖
        raise ImportError("绘图需要 matplotlib：python -m pip install -e .[report]") from exc

    steps = [float(s["step"]) for s in samples]
    values = [float(s.get("mean_health", s.get("health", 0.0))) for s in samples]

    fig, ax = plt.subplots(figsize=(9, 4))
    ax.plot(steps, values, linewidth=1.6)
    ax.set_xlabel("simulation step (s)")
    ax.set_ylabel("health (0-100)")
    ax.set_ylim(0, 105)
    ax.set_title(title)
    ax.grid(alpha=0.3)

    target = Path(out_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fig.tight_layout()
    fig.savefig(target, dpi=140)
    plt.close(fig)
    return target
