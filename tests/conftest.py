"""测试引导：让 `pytest` 在未执行 `pip install -e .` 时也能导入 src/roadpms。"""

from __future__ import annotations

import sys
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
