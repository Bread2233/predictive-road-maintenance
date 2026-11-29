# STATE

last_updated: 2026-11-29  session: 04   phase: P2（完成）
health: green

## 一句话现状

TraCI 主循环跑通，数据面可对账：一次完整 12 h 运行 **28 s**，`passage_event`
**恰好 10,000 行**（偏差 0.00%），670 辆车，每边 220–445 次，**15 条边失效**，
144 条 KPI、18,000 条快照、300 条交通窗口。四臂在 P2 的数据面逐字节相同
（哈希已验证）——差异只能来自调度，这证明没有策略分支漏进数据面。
90 个测试通过（含 1 个需要 SUMO 的端到端测试）。

## 下一步（≤3 条，按顺序）

1. **P3 闭环（关键一步）**：接 `maintenance/scheduler.py` → `work_order` →
   `executor` 完工 → `actuator` 限速/封道/重开。顺序必须是
   **先 VSS 降速、再 setAllowed 封道**（否则已在边上的车急刹）。
   验收：`work_order > 0`、`cost_ledger > 0`、A0 的 uptime 明显低于 A3。
2. **P3.1 工单完工率**：`rebuild` 4 h vs 窗口 12 h，必须报告
   "下发/完工/超时"三档，否则预防性会被"修了没修完"冤枉（STATE 老问题 3）。
3. **P4 预测**：`forecast` Top-5 命中率（需要 P3 产生的真实快照序列）。

## 对比实验的三个致命前提

1. **流量异质** ✅ 2.02×（ADR-0010，测试断言 ≥1.8×）
2. **校准是总开关** ✅ 15/20 资产失效，锚点 1.6 次（ADR-0011）
3. **窗口不截断收益** ⏳ P3 必须报告**工单完工率**（rebuild 4 h vs 窗口 12 h）

## 已知问题 / 正在踩的坑

- **uptime 恒为 1.0**：P2 没有执行器，`closed_lanes` 永远是 0。
  这是范围边界，不是 bug；可用率的方差要等 P3。
- **R-5 预算梯度可能是平的**：`budget.per_window` 必须 ≥ 一次 `rebuild`
  （否则 A1 退化成 A0），于是它远大于 3 次 `patch` 的钱，真正绑定的是
  `max_orders_per_window`。0.5×/2× 只在 rebuild 上体现，是悬崖不是边际曲线。
  **P7 前必须解决**（累计预算 or 预算×产能同缩放）。
- **R-6 台阶状健康度**：单次重卡 ≈ 11.7 点，patch 只回 25 点。
  报告需说明这是四次方法则的粒度，不是噪声。
- 事务边界是 1 个调度窗口（3600 步）：崩溃最多丢 1 h 事实。
  离线实验可接受，在线孪生不可接受（写进局限）。
- 主环线按**单向**建模（ADR-0009）；需求是**结构化**的（短环 + 全环），非真实 OD。
- 封道会引发急刹：P3 必须先 VSS 降速再 `setAllowed`。
- 控制台脚本（`roadpms-*`）在本机不在 PATH，等价写法 `python -m roadpms.cli.*`。
- **`edit` 工具在本仓库只写 draft 不落盘**：用 `write` 或脚本 patch，改完 grep 复核。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数/路网几何 | `config/scenario.yaml` |
| 快照/KPI 间隔、规模容差 | `config/scenario.yaml#simulation` |
| 短环份额与起点（流量异质） | `config/scenario.yaml#demand.short_loop` |
| 伤害系数、车队构成、校准目标 | `config/damage_model.yaml`（`scale` / `fleet` / `calibration`） |
| 预算、处治单价、分级阈值 | `config/maintenance.yaml` |
| 四臂的 trigger/selection/预算倍数 | `config/strategies/*.yaml` |
