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

