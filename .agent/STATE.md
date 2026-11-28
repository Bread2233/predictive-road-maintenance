# STATE

last_updated: 2026-11-28  session: 02   phase: P1b（完成）
health: green

## 一句话现状

路网 + 需求都真正生成并实测过：`roadpms-build` 产出 100 条边、50.00 km、20 资产、
670 车次；SUMO 实跑 43,200 s，670 辆全部到达，`vehroute` 统计 **10,000 次过边**，
边流量最忙 445 / 最闲 220（2.02×）。66 个测试通过（1 个 skip 等校准）。
伤害系数仍未校准（P1c），TraCI 主循环仍是 P2。

## 下一步（≤3 条，按顺序）

1. **P1c 校准**：用 `calibration.estimate_scale_k` 反解 `scale.truck_scale_k`。
   输入：实测每资产过边次数（约 220–445）、车队构成、目标每资产失效 1–2 次。
   验收：解锁 `test_truck_damage_within_calibrated_band`；单次重卡过桥 0.1–3 点。
2. **P2 主循环**：`simulation/runner.py` 接 TraCI，顺序固定为
   step → 过边差分 → 批量 INSERT passage_event → 快照 → KPI。
3. **P3 执行器**：`health=0` 先 VSS 降速再 `setAllowed`（避免急刹），
   并验证封道后绕行确实发生。

## 对比实验的三个致命前提

1. **流量异质**：✅ 已达成 2.02×（ADR-0010，有测试断言 ≥1.8×）。
2. **窗口不截断收益**：`rebuild` 4 h、窗口 12 h → P3/P7 必须报告**工单完工率**。
3. **校准是总开关**：太弱 → 全不失效；太强 → 全坏。两种情况下四臂曲线重合。

## 已知问题 / 正在踩的坑

- `scale.truck_scale_k` 仍是占位值（0.0050），`needs_calibration` 测试被 skip。
- 主环线按**单向**建模（ADR-0009），反向车行道视为对称、不重复计长。
- 需求是**结构化**的（两条短环 + 全环），不是真实 OD；报告需注明。
- 辅路绕行代价偏小（1 段 60 km/h vs 100 km/h），P3 需检查封道惩罚是否显著。
- **`edit` 工具在本仓库只写 draft 不落盘**：改用 `write` 覆盖或脚本 patch，
  改完必须 `grep` / `Select-String` 复核。
- 封道会引发急刹：P3 必须先 VSS 降速再 `setAllowed`。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数/路网几何 | `config/scenario.yaml` |
| 短环份额与起点 | `config/scenario.yaml#demand.short_loop` |
| 伤害系数、车队构成 | `config/damage_model.yaml` |
| 预算、处治单价、分级阈值 | `config/maintenance.yaml` |
| 四臂的 trigger/selection/预算倍数 | `config/strategies/*.yaml` |
