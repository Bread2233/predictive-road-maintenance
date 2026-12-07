# ADR-0020 看板：只读、分层、可测试

- **状态**：已采纳（`dashboard/data.py` + `dashboard/app.py` + `cli/dashboard.py`）
- **日期**：2026-12-02
- **触发**：P6。架构里一直留着 M6 看板（"后置，不阻塞主线"），
  但 HTML 报告只能看"定稿"，不能按运行/边/工单交互筛选。

## 背景

`outputs/comparison.html` 与 `outputs/gradient.html` 是**交付物**：零依赖、
双击可看、可以直接贴进答辩材料。它们的问题是静态——想回答"这条边为什么在第
18,000 步封了"、"这次运行的第 3 张工单修了什么"，得回去写 SQL。

看板补的是这个缺口，不是替代报告。

## 决策

### 1. 只读，绝不写库

所有连接都是 `connect(db_path, readonly=True)`。看板里没有 `INSERT` / `UPDATE`，
也没有调度入口。

理由：这个项目的核心主张是"决策逻辑只存在于 SQL（触发器 / 窗口函数）里"。
如果看板能改 `edge_health` 或下工单，就出现了**第二条决策路径**，
而且是不进 `cost_ledger`、不受预算约束的那条。审计会立刻失效。

### 2. 数据层与 UI 分层

```
dashboard/data.py   只读 SQL + 统一口径（不 import streamlit / pandas）
dashboard/app.py    Streamlit 排版（不重算任何指标）
cli/dashboard.py    启动器（streamlit run 需要它自己的 runner）
```

理由很实际：Streamlit 脚本**没法在 pytest 里直接跑**。把"读什么、怎么算"抽出来，
18 个数据层测试就能在只装 `.[dev]` 的环境里覆盖真实 SQL；`app.py` 只剩排版，
用 `AppTest` 做一次真实渲染冒烟即可。

分层还顺带保证了"不重算"：LCC 走 `analytics.lcca.cycle_lcc`，工单走
`repo.order_stats`，负债走 `backlog.sql`，对比走 `analytics.compare.load_runs`。
同一张表在看板、`roadpms-compare`、HTML 报告里必须是同一个数，否则评审会
先怀疑数据，再怀疑结论。

### 3. 可选依赖 + 独立入口

`pip install -e .[dashboard]`（streamlit + pandas）。核心包仍然只有 PyYAML，
因为仿真本身不需要看板——这是"可选"而不是"必需"的分界线。

入口 `roadpms-dashboard` 只做三件事：定位 `app.py`、检查依赖、转交参数。
`--check` 在没装 streamlit 时也返回 0：CI 用它验证"数据层能读、运行能被发现"，
而不必为了一个冒烟装整套 UI 依赖。

### 4. 用 AppTest 做渲染冒烟

`streamlit.testing.v1.AppTest` 在进程内执行真实脚本，能挡住
`st.dataframe(...)` 参数写错、列名不存在、pivot 失败这类"一打开就红"的问题。
断言直接盯元素：3 个指标 + 5 个标签页 + 6 张图。

### 5. 主实验排在梯度前面

`discover_runs()` 先按时间倒序，再**稳定**地把 `outputs/runs/` 排到
`outputs/gradient/` 前面。默认打开的是主实验，而不是最新的 ×0.5 运行——
梯度是补充实验，不该抢首屏。

## 后果

- **主交付不变**：`outputs/comparison.html` / `gradient.html` 仍是零依赖、
  可离线分发的交付物；看板是"想深挖时再开"的工具。
- **CI 多一个 job**：`.[dev,dashboard]` + 两个看板测试文件。主测试 job 不装
  streamlit（看板测试自动 skip）。
- **启动成本**：`streamlit run` 约 1 s，首屏加载 45 个运行约 2 s（只读元数据，
  不读时间序列）。

## 局限

- **没有实时刷新**：仿真跑完再看。要做"边跑边看"，得在 WAL 上轮询
  `kpi_timeseries` 的最大 step（仿真主循环与看板是两个进程，SQLite WAL 支持）。
- **不能离线分发**：vega-lite 图表依赖浏览器运行 streamlit 会话；
  要给评审一个"打开就能看"的文件，仍然用 HTML 报告。
- **只覆盖单次运行的深挖 + 四臂对比表**：资源梯度的曲线仍在
  `outputs/gradient.html` 里，看板只提示去哪看（避免把 scale 混进按策略聚合）。
- **没有权限模型**：本地单人使用。要多人共享，得先有"谁可以看哪些运行"。

## 复议触发

1. 若看板开始出现写操作 → 立即回滚。决策只能有一条路径。
2. 若某天需要"共享给不装 Python 的人" → 做静态导出，而不是要求对方装环境。
3. 若运行数超过 ~200 → 首屏扫描变慢，改成读 `manifest.json` 索引
   （它已经包含 strategy / seed / resource_scale / 结果）。

## 回归保护

- `test_dashboard_data.py`（18 例）：发现、概览口径、KPI 序列、健康度快照、
  预算窗口、工单/失效、成本含负债、对比表、**data 层不 import streamlit**
- `test_dashboard_app.py`（3 例）：真实渲染无异常、5 个标签页、6 张图、空目录降级
