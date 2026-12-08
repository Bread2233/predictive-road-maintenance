# WORKLOG

格式：`YYYY-MM-DD  Pn  [intent]/[result]  …`（追加，不倒序）

## 2026-11-27  P0  [intent]
按已确认架构建骨架：src/roadpms 七模块 + config + SQL + docs/adr + .agent。

## 2026-11-27  P0  [result]
建完并自检通过。

改动：
- `src/roadpms/` 七模块（common / cli / scenario / simulation / database / maintenance /
  analytics / dashboard）+ 5 个 CLI 入口
- `database/sql/`：001 表（14 张）、002 触发器（2 个）、003 种子、004 视图（5 个）、
  forecast / scheduler / kpi / run_summary
- `config/`：scenario / damage_model / maintenance + 3 个策略
- `docs/`：requirements、architecture、db_schema、methodology + ADR 0001–0007
- `tests/`：damage（含 actuator）、calibration、db_schema、integration CLI

验证：
- `python -m pytest -q` → 30 passed, 1 skipped, 5 deselected? 精确：29 passed + 1 skipped
- `roadpms-build --dry-run` → 25 段 × 2000 m = 50.00 km，20 资产，10,000 过边
- `roadpms-sim --dry-run` → 43,200 步，快照每 60 步，调度每 3,600 步
- `python -m roadpms.database.migrate --db outputs/runs/dev/run.db` → 14 表 / 5 视图 / 2 触发器

踩坑：
- `INSERT ... SELECT ... ON CONFLICT` 在 SQLite 解析失败 → 必须加 `WHERE true`
- `edit` 工具写入草稿但未落盘（多次 patch 丢失），改用 `write` 全量覆盖 + 脚本 patch，
  并用 `Select-String` 复核。**后续一律遵守这条。**

遗留：
- damage scale 未校准（P1c）
- 需求流量未用 SUMO 实测（P1b）
- `outputs/` 里只有一个空 dev.db 用于迁移自检，可删

## 2026-11-28  P0.2 + P1a  [result]
GitHub 化 + 路网落地。

改动：
- `LICENSE`（MIT）、`.github/workflows/ci.yml`、pyproject 元数据与 SQL package-data
- 预算缺陷修复：`per_window` 250k → 4M（必须 >= 一次 rebuild，否则 A1≡A0），
  加 3 条预算可行性测试
- `scenario/network_builder.py` 实现：25 主边 + 25 辅边 + 50 联络边，netconvert 编译，
  sumolib 回读校验；`paths.sumo_tool()`
- `config/scenario.yaml`：联络线 2 → 25（每节点一条，ADR-0009）
- ADR-0009、`tests/unit/test_network_plan.py`（5 纯函数 + 1 needs_sumo）

验证：
- `python -m pytest` → 59 passed, 1 skipped
- `roadpms-build` → 100 条边、50.00 km、20 资产
- 25 个单边封闭场景逐一验证均有绕行路径，无死端

遗留：需求生成（P1b）与伤害校准（P1c）未做。

## 2026-11-28  P1b  [result]
需求落地并实测。

改动：
- `scenario/demand.py`：短环 + 全环，整数反解车辆数，断言过边总数 == 10,000；
  最大余数法分配车队份额
- `scenario/sumocfg.py`：写出 scenario.sumocfg
- `cli/build_scenario.py`：串起路网 + 需求 + sumocfg + 资产
- `config/scenario.yaml`：`demand.short_loop`（share 0.45 / 10 边 / starts [0,12]）
- ADR-0010、`tests/unit/test_demand.py`

验证：
- `roadpms-build` → 670 车次，最忙 445 / 最闲 220（2.02×）
- SUMO 实跑 43,200 s：670 inserted / 670 arrived，vehroute 统计 **10,000 次过边**
- `python -m pytest` → 66 passed, 1 skipped

遗留：伤害校准（P1c）未做。

## 2026-11-28  P1c  [result]
损伤系数校准落地，并推翻了一条不可能成立的验收标准。

改动：
- `scenario/calibration.py`：新增 `calibrate()` / `CalibrationReport` /
  `AssetProjection`；锚点 = 最忙资产边 × 最脆弱资产系数
- `cli/calibrate.py` + `roadpms-calibrate` 入口：打印反解表，**漂移即返回非零**
- `config/damage_model.yaml`：回填 `scale.truck_scale_k`，新增
  `calibration.target_health_loss` / `calibration.drift_tolerance`
- `test_damage.py`：解锁原 skip 的校准测试，伤害带 0.1–3 → 5–25（附不可行性证明）
- `test_calibration.py`：+8 项端到端测试（锚点、失效区间、低流量不失效、漂移门禁）
- ADR-0011、OPEN.md（O-1/O-2/O-3 结案，新增 R-5/R-6）、methodology 局限重写

验证：
- `roadpms-calibrate` → 偏差 0.0%，退出码 0；15/20 资产失效，锚点 1.6 次、最闲 0.57 次
- 重卡过桥单次 11.70 点 / 车队均值 0.3596 / 小汽车 0.00003
- `python -m pytest` → 75 passed, 0 skipped

遗留：
- P2 TraCI 主循环未做。
- R-5：预算梯度可能被 `max_orders_per_window` 吞掉，P7 前要改成累计预算。

## 2026-11-29  P2  [result]
TraCI 主循环跑通，数据面可对账。

改动：
- `simulation/subscriptions.py`：`EdgeOccupancy` 边订阅差分（O(边)，排序确定）
- `simulation/collectors.py`：`TrafficAccumulator`（窗口内 passes/truck/均速/车·秒延误）
- `simulation/runner.py`：主循环（step → 差分 → 批量 INSERT → 快照 → KPI → 窗口），
  事务边界 = 调度窗口，规模断言 `simulation.passage_tolerance`
- `database/bootstrap.py`：sim_run / sim_param / treatment_catalog / edge / asset 登记
- `database/repo.py`：`seed_assets`
- `cli/run_sim.py`：真正调用 runner，打印偏差/失效/平均健康度
- `config/scenario.yaml`：`scenario_name`、`passage_tolerance`
- 测试：`test_edge_occupancy.py`（6）、`test_collectors.py`（7）、
  `test_runner_sumo.py`（needs_sumo，30 min 切片）
- ADR-0012

验证：
- 完整 12 h 运行：10,000 次过边（偏差 0.00%）/ 670 车 / 15 次失效 /
  144 KPI / 18,000 快照 / 300 交通窗口 / 28 s
- 四臂数据面哈希一致（do_nothing 与 reactive，3,600 步）
- `python -m pytest` → 90 passed

遗留：
- P3 执行器（限速/封道）未接：`closed_lanes` 恒 0、uptime 恒 100%。
- 调度派工与工单完工未接：`work_order` 仍为空。


## 2026-11-30  P3a  [intent]
接执行器与工单闭环：健康度 → 限速/封道（四臂都执行）、调度派工、工单三态、
完工回写健康度、LCC 记账；跑四臂验证差异。

## 2026-11-30  P3a  [result]
闭环跑通，并在过程中推翻了自己的排序目标。

改动：
- `simulation/actuator.py`：`OperationalState` / `merge_operational` / `EdgeActuator`；
  施工占道与健康度动作取严者；占道**从最左封**；`allow_full_closure` 开关（P3b 才开）
- `maintenance/scheduler.py`：`policy_window_budget` / `policy_max_orders` /
  `WindowPlan` / `decide_window`（纯函数，不碰 SUMO）
- `maintenance/executor.py`：`tick`（开工/完工）+ `issue_orders`（下单即占预算）
- `database/repo.py`：`scheduler_candidates` / `open_order_count` / `start_due_orders` /
  `finish_due_orders` / `record_budget_window` / `insert_cost` / `order_stats`
- `simulation/runner.py`：工单 tick + 执行器 sync + 窗口派工 + 用户延误成本
- `database/sql/scheduler.sql`：新增 `selection='expected_loss'`（ADR-0014）
- `database/sql/002_triggers.sql`：`repair` 状态不被过车覆盖；`close` 判重改为
  "上一次 reopen 之后"（修好又坏要能再计数）
- `config/scenario.yaml`：`departure_window_s` 36,000 → **25,200**
  （按最坏策略留排空时间，否则 A0 的车跑不完、过边数随策略变化）
- `config/maintenance.yaml`：`scheduler.*`、`work_zone.*`、`max_orders_per_window: 5`
- `experiments/run_all.py`：`--force` 先删旧库；只汇总本批次的 run（原来会把
  `p2_*`、单臂冒烟当成同策略的另一个 seed 平均进去）
- 测试：`test_executor.py`、`test_actuator.py`、`test_db_schema.py` 的
  `expected_loss` 回归用例
- ADR-0013、ADR-0014；ADR-0004/0008、README 同步

验证（seed 42/43/44，均值）：
- `python -m pytest` → 116 passed
- A0 79.50% / A1 80.73% / A2 88.59% / A3 87.65% 可用率
- 失效 15.67 / 15.67 / 10.0 / 10.0；下发-完工 0-0 / 8-3 / 26.7-21.7 / 28.3-23.3
- 过边 9,961–10,000（A2/A3 恰好 10,000），全部在 ±5% 容差内
- A3−A2 逐 seed：−0.47/−1.41/−0.96 pp，−0.42/−1.56/−1.08 M，失效 0/0/0

踩坑（都已修，勿回退）：
- 封最右道 → `wrong lane` 传送 → 过边丢 4.93%
- 产能按"每窗口下单数"算 → rebuild 4 h 同时开 12 个工作面，A1 8 单只完工 3 单
- `health_after` 与 `health_gain` 对不上：完工时刻读当前健康度再加增量才对
- `benefit_cost` 排序在预算不绑定时会"挑肥拣瘦"（详见 ADR-0014 与回归测试）

遗留：
- P3b：动态绕行（`findRoute`/rerouting）后打开 `allow_full_closure`
- 单窗口预算从不绑定（2.8 M < 4 M），P7 前要与产能同缩放（R-5）
- 12 h 窗口内 LCC 绝对值不可比，需 P7 年化（ADR-0006）
## 2026-12-02  session 06  P3b 动态绕行（评估后否决）

[intent] 接 SUMO rerouting，让"忙边失效"的代价体现为用户延误；然后打开 allow_full_closure。

[result]
做了实验，结论是**不启用**，并把理由写成 ADR-0015。

改动：
- `config/scenario.yaml`：新增 `routing.*`（默认 `enabled: false`），注释写明实测数字
- `scenario/sumocfg.py`：`render_sumocfg(rerouting=...)` 支持 `<routing>` 块（opt-in）
- `tests/unit/test_sumocfg.py`：默认无 routing 块 / 显式请求时有 / 场景文件默认关闭
- `docs/adr/0015-rerouting-scale.md`：实验数据、自反馈诊断、全封的行程时间算术
- 同步 `.agent/OPEN.md`（O-4/O-6/O-10、R-7）、`docs/methodology.md`

验证：
- 重路由 + 无降速（关执行器）：10,000 过边、0 传送、单边 220–445 → 重路由本身无害
- 重路由 + 真实 do_nothing：6,452 过边（−35.5%）、失效 15 → 1、122 辆车只走 2 段就切辅路
- 恢复静态路由后 do_nothing：9,988 过边、失效 15、可用率 80.11%（与 P3a 基线一致）
- `python -m pytest`：119 passed

遗留：
- O-10：真实路径选择需要辅路容量/排队 + 路径选择模型 + "计划/实际过边"两栏口径，三件一起做
- R-7：用户延误被高估，报告里不能单靠用户成本论证"不修更贵"
## 2026-12-02  session 07  P4 预测（命中率实测 + 修盲区）

[intent] 修 `forecast` 对 health=0 的漏报，做 Top-5 命中率，决定 `use_forecast` 去留。

[result]
三件事都做了，结论是"修好盲区，但预测在 1,000 步视野下没跑赢看健康度"。

改动：
- `database/sql/forecast.sql`：新增 `risk_kind`（failed/forecast，已失效的边必须上榜）、
  `as_of_step`（回放只用当时可见的快照）、`include_failed`（评估只看未失效）；
  斜率加**长期车流损伤速率下限**（`max(−dh, Σdamage/已运行步数)`），修掉"平台段斜率 0
  → 剩余寿命 ∞ → 不预警"；新增 `rate_source` 便于审计
- `database/sql/004_views.sql`：`v_edge_risk` 同步同一口径（R-4）
- `analytics/forecast_eval.py`：回放整条 run 算 P/R，并与"按健康度取最低 5 条"对比
- `cli/forecast.py`：`--evaluate`；表格新增 类型/速率来源
- `repo.forecast`：`as_of_step` / `include_failed`
- 四臂配置：删除从未被读取的 `use_forecast`
- ADR-0016；同步 ADR-0003（复议结果）、methodology §3.1、requirements、db_schema、OPEN

验证：
- `python -m pytest`：122 passed（+3：已失效上榜、车流下限、评估器自检）
- 修复前 recall：0–35%；修复后：A0 65–77%、A1 同、A2 47–49%、A3 32–41%
- 基线（按健康度）：76–94% —— 预测仍输
- 视野敏感性（do_nothing_s42）：1,000 步 R=65.3%、3,600 步 R=77.2%、10,800 步 R=63.5%
- 根因：1,000 步 = 16.7 min，从 50 点掉到 0 要 ~4 h，视野内只能预警 health < 4 的边

遗留：
- O-11：视野与退化速率不匹配；要接预测先改 horizon ≥ 3,600 并重跑 A3 vs A2
- 下一步 P7：LCC 年化（否则"不修最省"）
## 2026-12-02  session 08  P7a LCC 年化（周期 LCC + 期末续建负债）

[intent] 解决 O-8：12 h 窗口里局方 15 M、用户 4 k，直接比 LCC 会得出"不修最省"。

[result]
加了"期末续建负债"并把成本按 CRF 年化，结论翻转且能拆成三层。

改动：
- `database/sql/backlog.sql`（新）：一次运行仍 health = 0 的边数、重建负债、
  资产存量价值、路网里程。单价用 `treatment_catalog.rebuild`
- `repo.renewal_backlog()`
- `analytics/lcca.py`：`cycle_lcc()`（台账 + 负债 → 周期 LCC → CRF 年化 → $/(km·年)）、
  `straight_line_cost_per_km_year()` 作交叉校验
- `analytics/compare.py`：`lcc` 的口径改为**周期 LCC**；新增 `rebuild_liability`、
  `lcc_per_km_year`、`window_lcc`、`asset_value`、`remaining_asset_value`
- `analytics/report.py`：新增 LCCA 明细表（含 CRF、直线摊销、剩余资产价值）
- `database/bootstrap.py`：`discount_rate` / `analysis_years` 镜像进 `sim_param`
- `cli/compare.py`：表格加 期末负债 / 周期LCC / $/(km·年)，并打印 CRF
- `cli/__init__.py`：成本量级改用千分位（原来 5.401e+07 不可读）
- ADR-0017；同步 ADR-0006（P7 补充）、methodology §5（推翻旧"充要条件"）、
  requirements、db_schema、README

验证：
- `python -m pytest`：131 passed（+9：7 个 LCCA 公式/翻转用例、2 个 backlog 用例）
- 3 seed 均值：A0 56.41 M / $90,526；A1 56.41 M / $90,526；A2 39.04 M / $62,659；
  A3 40.42 M / $64,874
- 反应式在 3 个 seed 上都与不修**完全相等**：花 10.8 M 重建 3 条边，
  期末负债正好降 10.8 M，净收益 0
- A3 vs A2：1 胜 2 负，均值 +3.5%，与 ADR-0014"无收益"一致
- 敏感性：r ∈ {3%,5%,7%} × N ∈ {10,20,30}，9 组排序全部
  uniform < priority < reactive ≈ do_nothing
- 报告实测：priority_preventive_s42 周期 LCC 36,903,711 → $59,225/(km·年)

遗留：
- P7b 预算梯度仍是平的（R-5：预算从不绑定，绑定的是施工队）
- 负债在 health = 0 处是跳变；本数据没踩到，引入部分失效时要改成连续口径
- 用户成本可忽略 → "预防靠省延误"不成立，收益来自少重建（写进 ADR-0017 局限）
## 2026-12-02  session 09  P5 报告与图（零依赖内联 SVG）

[intent] 把三层结论、预测的负结果、LCC 敏感性装进一页能直接打开的文件。

[result]
`outputs/comparison.html`（约 61 KB）已生成并逐项核对。

改动：
- `analytics/plots.py`（重写）：`bar_chart_svg` / `stacked_bar_svg` / `line_chart_svg`，
  纯字符串 SVG；`_nice_max` 加 1.2/1.5/3/4/6/8 档（否则 56.4 被画到 100 的轴上，
  柱子只剩半高）；`_text_width` 估中英混排宽度给图例排版
- `analytics/report.py`：`render_comparison_report()`——汇总表 + 逐 seed 明细 +
  6 张图 + `_conclusions()`（数据驱动三层结论）+ `_forecast_rows()`（现场回放预测）
- `cli/report.py`：`--compare` / `--runs-dir` / `--reference` / `--run-ids`
- `tests/unit/test_report_render.py`（新，9 例）：SVG 合法 XML、柱高/总量/折线点数、
  负债进表、结论降幅由数据算出、缺参考臂降级、空目录报错
- ADR-0018；同步 README（命令 + 进度）、requirements 第 9 行、methodology §7

验证：
- `python -m pytest`：140 passed（+9）
- 报告实测：6 张 SVG 全部可被 xml.etree 解析；表格与终端 `roadpms-compare` 逐格一致
- 预测现场回放（do_nothing_s42）：1,000 步 65% vs 基线 94%（−29 pp，中位提前 8 min）、
  3,600 步 77% vs 88%（−11 pp，提前 27 min）——与 ADR-0016 方向一致
- 逐 seed 表 12 行，A3 vs A2 仍是 1 胜 2 负

遗留：
- 图的种类只有三种；若 P7b 要画预算梯度曲线族，需评估折线叠加或引 matplotlib
- `_forecast_rows` 让报告慢约 8 s；批量出报告时要加缓存
- SVG 中文字体走浏览器默认，缺字体时退化为方框（数字与布局不受影响）

## 2026-12-02  session 10  P7b 资源梯度（预算 × 产能同缩放）

[intent] 回答 R-5：结论对资源规模是否稳健、"优先级"的价值是否随资源变化。

[result]
30 次运行（3 臂 × 3 seed × ×0.5/×1/×2 + A0 参考线 3 次）跑完，出表出图。

改动：
- `maintenance/scheduler.py#scaled_limits()`：预算与产能同乘，产能下限 1 支；
  `config/maintenance.yaml#budget.resource_scale` 默认 1.0
- `cli/run_sim.py#--resource-scale`：先按基线读一次算绝对预算/队伍数，再覆盖
- `database/bootstrap.py`：`budget_max_orders` / `resource_scale` 镜像进 `sim_param`
- `experiments/resource_gradient.py`（新）：`plan_runs` / `aggregate_gradient`（按
  (strategy, scale) 分桶）/ `to_markdown` / `render_html`；梯度默认写 `outputs/gradient/`
- `analytics/compare.py`：`load_run` 带出 `resource_scale`；`load_runs` 自动发现时
  跳过 `resource_scale != 1`（否则 3 个 scale 被当成 3 个 seed 平均）
- `simulation/manifest.py`（新）+ `cli/manifest.py`（新）：每次运行写 `manifest.json`
  （config_hash / git commit / SUMO 版本 / 资源 / 结果 / 期末负债），历史运行可补写
- `tests/unit/test_resource_gradient.py`（11 例）、`tests/unit/test_manifest.py`（4 例）
- ADR-0019；同步 README、architecture、SUBMISSION_CHECKLIST、DECISIONS D-019

验证：
- `python -m pytest`：155 passed（+15）
- ×1 复现主实验：`reactive_s42_x1` 与 `outputs/runs/reactive_s42` 逐项相同
  （可用率 81.48%、失效 15、局方 10.8 M、负债 43.2 M）
- A1 的 $/(km·年) 在 ×0.5/×1/×2 三档完全一致（90,526）：多给资源只把重建钱
  从"负债"搬进"台账"，零和
- A2：68,247 → 62,659 → 43,702；A3：76,015 → 64,874 → 41,487（×0.5 → ×2）
- A3 vs A2：×0.5 +11.4%（0 胜 3 负）、×1 +3.5%（1 胜 2 负）、×2 −5.1%（1 胜 1 平 1 负）
- ×0.5 的反应式完工 0 单（2 M 付不起 3.6 M 重建），与 A0 逐项相同——阶跃不是渐变
- `outputs/gradient_summary.md` / `outputs/gradient.html` 已生成

遗留：
- 资源系数只乘预算与队伍数，工期/动员/单价不变（ADR-0019 局限）
- ×2 的 A3 优势是 seed 44 一例驱动，要当结论用需补到 ≥10 seed（R-9）
- 纯预算梯度（累计预算、跨窗口结转）没做，预算仍不绑定

## 2026-12-07  session 11  P6 看板（只读 / 分层 / 可测试）

[intent] 补上交互式看板：HTML 报告只能看"定稿"，回答不了"这条边为什么在第 18,000 步封了"。

[result]
`roadpms-dashboard` 可用；五个标签页（概览 / 健康度 / 工单与成本 / Top-5 风险 / 四臂对比），
数据层 18 例 + 渲染冒烟 3 例全部通过。

改动：
- `dashboard/data.py`（新）：只读数据层。`discover_runs`（主实验 + `outputs/gradient/` 打标签）、
  `run_overview`（LCC 走 `cycle_lcc`）、`kpi_series`、`health_history`、`edge_snapshot`、
  `cost_breakdown`（含期末负债）、`budget_windows`、`work_orders`、`failures`、`top_risk`、
  `comparison_rows`（复用 `load_runs`）
- `dashboard/app.py`（重写）：之前只是占位且带乱码 emoji；现在六个指标卡 + 六张图 +
  五张表，`st.dataframe` 不再传 `use_container_width`（1.68 默认 stretch，传了只报废弃警告）
- `cli/dashboard.py`（新）：`--port` / `--check`，转发 `streamlit run`
- `dashboard/__init__.py`：去掉 eager import app（`data` 必须能在没装 streamlit 时导入）
- `tests/conftest.py`：新增 `make_run_db` 工厂夹具（2 边 / 2 KPI / 1 完工单 / 1 失效 / I_1 归零）；
  **保留** 原有的 `sys.path` 引导（新克隆不装包也能跑）
- `tests/unit/test_dashboard_data.py`（18 例）、`tests/unit/test_dashboard_app.py`（3 例，AppTest）
- `pyproject.toml`：删过期的 `report = ["matplotlib>=3.8"]`；加 `roadpms-dashboard` 入口
- `docs/results.md`（新）：一页结果汇总（三层结论 / 资源梯度 / 预测负结果 / 敏感性 / 局限）
- `docs/adr/0020-dashboard.md`；同步 README（徽章 176、入口 9 个、ADR 20 份、P6 勾选）、
  architecture（ADR 索引 + 模块边界）、SUBMISSION_CHECKLIST、CI（独立 dashboard job）
- 清库：`outputs/runs/p2_*` 三个早期调试运行移到 `outputs/archive/p2/`（它们可用率 100%、
  LCC 0，混在主实验目录里会让 `roadpms-compare` 的均值失真）

验证：
- `python -m pytest`：176 passed（+21）；**不设 PYTHONPATH** 也能跑（已恢复 conftest 引导）
- `roadpms-dashboard --check`：发现 45 个运行，未装 streamlit 时退 0（CI 契约）
- 真实库 AppTest：无异常、6 图 6 表、默认打开 `priority_preventive_s44`（主实验）
- 主实验四臂重算（移走 p2_* 后）：A0 79.50 / A1 80.73 / A2 88.59 / A3 87.65%，
  LCC 90,526 / 90,526 / 62,659 / 64,874 —— 与之前一致

补充（同日）：
- **结果快照入库**：`docs/reports/comparison.html` / `gradient.html`（`outputs/` 被
  gitignore，公开仓库否则看不到结果）+ `docs/reports/README.md` 说明生成命令与过期条件
- **看板截图**：`docs/images/dashboard-overview.jpg`，README 顶部展示
- **修 KPI 单位**：`kpi_timeseries.network_uptime` 是 0..1 小数，`run_overview` 的
  fallback 原来直接当百分数（真实库会显示 0.86%）；改为 ≤1 时 ×100。夹具同步改成
  0..1，测试从"喂百分数"改成"喂真实语义"
- **指标卡金额压缩**：`$15,500,000` 在 4 列布局里被截成 `$15,5…`，改成 `$15.5M` /
  `$71.2k`；对比表金额换成 `M$` / `k$` 单位并写进表头
- 删 `项目描述.txt`（内容已完整转写进 `docs/requirements.md`）

遗留：
- 看板无实时刷新；要"边跑边看"需在 WAL 上轮询 `kpi_timeseries` 最大 step
- 运行数 > ~200 时首屏扫描变慢，届时改读 `manifest.json` 索引
- 报告快照会随 seed/配置变化而过期，README 已注明"以新生成的为准"

### 首次 GitHub CI（同日）

推送后 CI 全红，两个原因都是"只在本机能跑"：

1. `needs_sumo` 标记只声明不 skip：`test_runner_sumo` 与 `test_netconvert_builds_connected_network`
   在 ubuntu-latest 上找不到 SUMO 直接 RuntimeError。→ `tests/conftest.py` 加
   `pytest_collection_modifyitems`：`sumo_home()` 失败就给 `needs_sumo` 用例贴 skip。
   本机照常跑（176 passed），CI 跳 2 个。
2. 看板渲染冒烟全红（`DeltaGeneratorSingleton instance already exists!`）：原因不是
   streamlit 版本，而是 `test_data_layer_imports_without_streamlit` 在同一进程里
   `sys.modules.pop("streamlit")`，后续 AppTest 重新执行 `streamlit/__init__.py`，
   而该全局单例只能构造一次。→ 改成**干净子进程**跑 `python -c "import roadpms.dashboard.data"`
   断言 `sys.modules` 里没有 streamlit。CI 命令顺序（data 先、app 后）也复现过一次。

验证：本地 `pytest tests/unit/test_dashboard_data.py tests/unit/test_dashboard_app.py` 21 passed；
模拟无 SUMO（清 `SUMO_HOME` + PATH 去掉 sumo）时 2 skipped。

## 2026-12-07  session 12  发布到 GitHub（v0.1.0）

[intent] 把项目作为公开个人项目发布，并保证 CI 与展示链路都能用。

[result]
https://github.com/Bread2233/predictive-road-maintenance 公开，CI 绿，打 `v0.1.0` 并建 Release。

发布过程中修的两处"只在本机能跑"：
- `needs_sumo` 只声明不 skip → conftest 在 `sumo_home()` 失败时自动 skip（CI 跳 2 个）
- 看板测试 `sys.modules.pop("streamlit")` 破坏 `DeltaGeneratorSingleton` → 改子进程验证

另外：
- 作者信息统一为 `Bread2233 <121373713+Bread2233@users.noreply.github.com>`
  （`git filter-branch`，未推送前重写，共 18 个提交）
- 默认分支 `main`；topics 已设置（sumo / traci / sqlite / predictive-maintenance …）
- GitHub Pages 从 `docs/` 发布：首页 `docs/index.html` + 两份报告在线可看
- `docs/reports/` 是结果快照（outputs/ 被 gitignore）；README 顶部放看板截图
- `scripts/README.md`：说明 PowerShell 脚本只是 CLI 的包装

验证：CI 3 个 Python 版本 + dashboard job 全绿；Pages 首页与 `/reports/*.html` 均 200。

## 2026-12-07  session 13  10 seed 复测（R-2 / R-9 结案）

[intent] R-9 明确写着"×2 档的 A3 优势只有 1 例，要写这句先补到 ≥10 个 seed"；
R-2 也只跑了 3 个 seed。把主实验与资源梯度都扩到 seed 42–51。

[result]
跑了 140 次：主实验 4 臂 × 10 seed（新增 28 次）+ 梯度 3 臂 × 10 seed × 3 档加 A0
参考线（新增 70 次），单次约 46 s。

跑之前的两个前置校验（否则 10 个 seed 白跑）：
- 11-30 的主实验与 12-02 的梯度 `x1` 同 seed 指标**逐位相同**（80.25174965034965% /
  15 失效 / $86,674.30）→ 配置自 12-02 未漂移，新旧可比
- 现场重跑 `do_nothing_s42`：过边 9,988、负债 54,000,000、用户成本 7,668.51，与库里
  那份**到分相同**，`data/` 重生成后 `git status` 干净 → 确定性成立

主实验（10 seed 均值 ± sd）：
- A0 79.30±0.68% / 15.6 失效 / $90,141±4,040
- A1 80.54±0.68% / 15.6 / $90,141（与 A0 逐 seed 差 ≤123 元）
- A2 87.86±0.89% / 10.0 / $64,675±3,574
- A3 87.47±1.05% / 10.0 / $65,581±4,360

结论变化：
- **A0→A2 由 −31% 变 −28%**：原 3 个 seed 恰好对 A2 偏有利。钱账换成
  "局方 15.8 M 换 31.7 M 负债减少（2.00×）、净省 15.9 M"。
- **A3 vs A2 由 +3.5%（1 胜 2 负）变 +1.4%（6 胜 4 负、中位数 −1.0%）**，
  但拿到了更硬的证据：**失效条数在 10/10 个 seed 上完全相同**。排序没有改变任何
  一条边的命运，只改了 patch/rebuild 搭配与期末负债。
- 梯度：+11.4/+3.5/−5.1 → **+6.9/+1.4/−1.3**。×0.5 更稳（9/10 更差、中位数 +8.7%、
  失效集合只有 3/10 相同）；**×2 的 −1.3% 中位数 0.0%、7/10 更差、由 seed 44 单例驱动
  → 撤回"资源充裕时排序更好"（R-9 结案）**。

途中排除的两个假警报：
- s42/s45 指标"完全一样"看起来像 seed 没生效。实际是 LCC 以 3.6 M（一条边重建价）
  为粒度跳变：需求是固定时刻表（`demand.py` 无随机数），seed 只影响 SUMO 内部随机性
  与 20 个桥隧抽样，失效条数只取三档。已写进 results.md §6 局限。
- 后台跑批第一次只给 30 s 超时，被 SIGTERM 打断在 `do_nothing_s45`；`_is_finished`
  判为未完成、下次自动删库重跑，没有脏数据。

同步更新：results.md（§1 §2 §5 §6 重写）、README LCC 一句、docs/index.html 指标卡与
三层结论、methodology.md 两张表、reports/README.md 命令、docs/reports/*.html
（重新生成，含 40 行逐 seed 表）、ADR-0006/0013/0014/0017/0018/0019 各加
「10 seed 复测」小节（旧表不改数字）、DECISIONS D-021、OPEN R-2/R-5/R-8/R-9、STATE。

验证：`python -m pytest` 176 passed；两份 HTML 含新数字且无旧数字残留。

## 2026-12-08 · session 14 · O-9 的口径那一半：车公里加权可用率（ADR-0021）

[intent]
结论 3（"按流量排序无收益"）最大的软肋是度量：`network_uptime` 按车道等权，
救忙边与救闲边的容量收益相同。ADR-0014 把"改用车公里加权口径"写成了复议条件。
先做它，因为它能在**现有 40 次运行**上离线算，不动需求模型、不改任何已有数字。

[result]
1. 新增 `analytics/availability.py`：从 `edge_health_history + work_order +
   treatment_catalog` 重放每条边的封道车道数，得到
   `uptime_vkt = 1 − Σclosed·w/Σlanes·w`（w = 计划过边数 445/220）。
   **自检门**：重放的车道等权值必须等于 `kpi_timeseries.network_uptime`，
   40 次运行最大偏差 **3.3e-07**（只剩 SQL ROUND(...,6) 误差）→ 重放可信。
2. 新增 `roadpms-vkt`（`python -m roadpms.experiments.vkt_uptime`）→
   `docs/reports/vkt-uptime.md`；`load_run` 多一列 `uptime_vkt_pct`，
   对比表/对比页/CLI 各加两列（可用率车公里、Δ车公里）。
3. 结果（10 seed）：A0 76.98 / A1 78.35 / A2 86.53 / A3 86.06 %。
   **A3 − A2：车道等权 −0.40 pp → 车公里加权 −0.46 pp，10/10 个 seed 同号，4 胜 6 负。**
   换口径**不翻盘**；"养护值不值"反而更强（A0→A2 +8.56 pp → +9.55 pp）。
4. 机制（可查）：40 次运行里**低流量边一次都没失效**（忙/闲失效 = x / 0.0），
   加权只是在一个同权重的子集里重新加权；且期末负债按结构里程计、与流量无关；
   施工占道也发生在忙边上。→ 流量信息已被 `health`（累积损伤）吸收，
   `expected_loss` 再乘 `passes` 是重复计数。
5. 顺带发现：`failure_actuator.full_closure_after_steps` 在代码里没有读取点
   （失效边不会自动全封）。已在 config 注释里标"未实现"，重放按 lanes−1 实现，与实测一致。

验证：`python -m pytest` **182 passed**（新增 `tests/unit/test_availability.py` 6 项）；
46 个相对链接无死链；`docs/reports/comparison.html` 重新生成（多一列 + 新结论条目）。

遗留：O-9 的另一半（点对点 OD 需求）**没做**，ADR-0021 给了明确预期：单改需求
不会反转，因为失效集合本来就全在忙边上；要做必须同时上第二口径（已就位）。

## 2026-12-08 · session 14b · GitHub 门面校准（不改结论，只改"第一眼"）

[intent]
v0.3.0 之后做了一次"陌生人视角"检查：仓库描述/topics/LICENSE/Pages/Releases/CI 都合格，
但门面有 5 处一眼可见的不一致（徽章写 176、ADR 写 20 份、CLI 写 9 个、About 的 Website 空着、
Pages 首页无 description/og），且 README 首屏看不到任何结论数字。

[result]
- `README.md`：tests 徽章 176→182；ADR 20→21 份（补"车公里加权可用率"）；CLI 9→10 个
  （补 `roadpms-vkt`）；**首屏加 4 行「结果速览」**（79.3→87.9%、LCC −28%、A3−A2 两口径、
  A1≡A0），截图下移。
- `SUBMISSION_CHECKLIST.md`：ADR 篇数、pytest 数（182/179，未装 dashboard 时）对齐；
  "raw.githack" 改成 GitHub Pages（实际在用）。
- `docs/index.html`：补 `<meta name="description">` + og/twitter 标签（og:image 指向
  看板截图，实测 200 / image/jpeg）→ Pages 链接被分享时不再是白板。
- 仓库 About 的 **Website 字段**（`homepage`）由空设为 Pages 地址（API PATCH，HTTP 200）。
- 自定义 social preview 与英文摘要**没做**（前者只能手动上传，后者与中文定位冲突）。

验证：CI 绿（f252760）、Pages 部署成功、线上 HTML 含 og/description、
GitHub 渲染页含「结果速览」「tests-182」「21 份」「10 个命令行」。结论零改动。
