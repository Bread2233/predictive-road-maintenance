# STATE

last_updated: 2026-11-28  session: 03   phase: P1c（完成）
health: green

## 一句话现状

场景三件套齐了：50 km 路网（100 条边）、10,000 过边需求（670 车次，2.02× 流量差异）、
损伤系数已反解并加了漂移门禁。按校准预期 15/20 资产在 12 h 内失效 1–1.6 次，
低流量资产 0.57 次、不失效 —— 流量异质已经转化成失效异质。
**75 个测试全绿，0 skip。** TraCI 主循环是 P2。

## 下一步（≤3 条，按顺序）

1. **P2 主循环**：`simulation/runner.py` 接 TraCI。顺序固定：
   step → 过边差分 → 批量 INSERT `passage_event`（`damage_delta` 由
   `damage_from_config` 算）→ 触发器扣血 → 快照 → KPI。
   验收：跑满 43,200 s，`passage_event` = 10,000 行，`edge_health` 出现 `failed`。
2. **P3 执行器**：`health=0` 先 VSS 降速再 `setAllowed`（避免急刹），
   并验证封道后绕行确实发生（ADR-0009 的 25 个封闭场景）。
3. **P4 预测**：`forecast` Top-5 命中率，需要 P2 产出的真实快照。

## 对比实验的三个致命前提

1. **流量异质** ✅ 2.02×（ADR-0010，测试断言 ≥1.8×）
2. **校准是总开关** ✅ 锚点 1.6 次 / 最闲 0.57 次，漂移门禁 10%（ADR-0011）
3. **窗口不截断收益** ⏳ `rebuild` 4 h vs 窗口 12 h：P3/P7 必须报告**工单完工率**

## 已知问题 / 正在踩的坑

- **R-5 预算梯度可能是平的**：`budget.per_window` 必须 ≥ 一次 `rebuild`
  （否则失效边永远修不起，A1 退化成 A0），于是它远大于 3 次 `patch` 的钱，
  真正绑定的是 `max_orders_per_window`。0.5×/2× 只在 rebuild 上体现，
  是悬崖不是边际曲线。**P7 前必须解决**（累计预算 or 预算×产能同缩放）。
- **R-6 台阶状健康度**：单次重卡 ≈ 11.7 点，patch 只回 25 点。
  报告需说明这是四次方法则的粒度，不是噪声。
- 主环线按**单向**建模（ADR-0009），反向车行道视为对称、不重复计长。
- 需求是**结构化**的（两条短环 + 全环），不是真实 OD；报告需注明。
- 辅路绕行代价偏小（1 段 60 km/h vs 100 km/h），P3 需检查封道惩罚是否显著。
- 封道会引发急刹：P3 必须先 VSS 降速再 `setAllowed`。
- 控制台脚本（`roadpms-*`）在本机不在 PATH，等价写法 `python -m roadpms.cli.*`。
- **`edit` 工具在本仓库只写 draft 不落盘**：用 `write` 或脚本 patch，改完 grep 复核。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数/路网几何 | `config/scenario.yaml` |
| 短环份额与起点（流量异质） | `config/scenario.yaml#demand.short_loop` |
| 伤害系数、车队构成、校准目标 | `config/damage_model.yaml`（`scale` / `fleet` / `calibration`） |
| 预算、处治单价、分级阈值 | `config/maintenance.yaml` |
| 四臂的 trigger/selection/预算倍数 | `config/strategies/*.yaml` |
