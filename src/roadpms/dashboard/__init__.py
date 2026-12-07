"""M6 实时看板（只读；可选依赖 ``pip install -e .[dashboard]``）。

- `data.py`：数据层——只读 SQL + 统一口径，**不依赖 streamlit / pandas**，
  因此 pytest 能直接覆盖；
- `app.py`：Streamlit 页面——只负责排版，不重算任何指标；
- 入口：`roadpms-dashboard`（见 `roadpms/cli/dashboard.py`）。

不在这里 import `app`：`app` 依赖 streamlit，而 `data` 不需要。让两者解耦，
测试与 CI 才能在没装看板依赖的环境里跑。
"""
