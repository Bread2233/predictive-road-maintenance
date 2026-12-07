"""roadpms-dashboard —— 启动 Streamlit 看板。

Streamlit 必须用它自己的 runner（``streamlit run app.py``）启动，不能像普通
CLI 那样直接调 ``main()``（会缺 ScriptRunContext）。所以这个入口只做三件事：
定位 ``app.py``、检查可选依赖、把参数转交过去。

用法：

```powershell
roadpms-dashboard                 # 默认 8501 端口，自动开浏览器
roadpms-dashboard --port 8600
roadpms-dashboard --check         # 只检查依赖与数据目录，不起服务（CI 冒烟用）
```
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path


def _app_path() -> Path:
    return Path(__file__).resolve().parents[1] / "dashboard" / "app.py"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="roadpms-dashboard", description="启动只读看板（Streamlit）"
    )
    parser.add_argument("--port", type=int, default=8501, help="监听端口（默认 8501）")
    parser.add_argument(
        "--check",
        action="store_true",
        help="只检查依赖与可读运行，不起服务；未装 streamlit 也返回 0（CI 用）",
    )
    args = parser.parse_args(argv)

    from roadpms.dashboard import data

    runs = data.discover_runs()
    print(f"可读运行：{len(runs)} 个")
    for ref in runs[:5]:
        print(f"  - {ref.label}  ({ref.db_path.parent.name})")
    if len(runs) > 5:
        print(f"  … 另有 {len(runs) - 5} 个")

    try:
        import streamlit  # noqa: F401
    except ImportError:
        print("未安装可选依赖：python -m pip install -e .[dashboard]")
        if args.check:
            print("[check] 数据层可用，跳过 UI（未装 streamlit）。")
            return 0
        return 2

    if args.check:
        print("[check] streamlit 已安装，数据层可用。")
        return 0

    app = _app_path()
    if not app.exists():
        print(f"找不到看板脚本：{app}")
        return 2

    print(f"启动：http://localhost:{args.port}")
    command = [
        sys.executable,
        "-m",
        "streamlit",
        "run",
        str(app),
        "--server.port",
        str(args.port),
    ]
    return subprocess.call(command)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
