# STATE

last_updated: 2026-11-28  session: 02   phase: P1a（完成）
health: green

## 一句话现状

路网已真正生成：`roadpms-build` 用 netconvert 产出 100 条边
（25 主环线 + 25 辅路 + 50 联络线），主环线精确 50.00 km，20 个桥隧资产；
25 个"单边全封"场景逐一验证均有绕行路径。
59 个测试通过（1 个 skip 等校准）。需求生成与伤害校准仍是 P1b/P1c。

## 下一步（≤3 条，按顺序）

1. **P1b 需求（含流量异质性）**：`scenario/demand.py` 出 `.rou.xml`。
   必须让边流量有差异（建议：40% 车走 10 条边的短环、60% 走全环），
   否则 A3（按流量排序）退化成 A2，核心论点没有方差。
   验收：跑满 43,200 s，`passage_event` 计数 = 10,000 ± 5%。
2. **P1c 校准**：`calibration.estimate_scale_k` 反解 `scale.truck_scale_k`，
   目标每个资产失效 1–2 次；解锁 `needs_calibration` 测试。
3. **P2 主循环**：`simulation/runner.py` 接入 TraCI，按
   step → 过边差分 → 批量 INSERT → 快照 → KPI 的顺序跑通。

## 对比实验的三个致命前提（P7 之前必须成立）

1. **流量异质**：25 条边流量相同 → `priority_score` 退化成只看健康度，A3 ≈ A2。
2. **窗口不截断收益**：`rebuild` 4 h、窗口 12 h，必须报告**工单完工率**。
3. **校准是总开关**：太弱 → 全不失效；太强 → 全坏。两种情况下四臂曲线重合。

## 已知问题 / 正在踩的坑

- `scale.truck_scale_k` 仍是占位值（0.0050），`needs_calibration` 测试被 skip。
- 主环线按**单向**建模（ADR-0009），反向车行道视为对称、不重复计长。
- 辅路绕行代价偏小（1 段 60 km/h vs 100 km/h），P3 需检查封道惩罚是否显著。
- **`edit` 工具在本仓库只写 draft 不落盘**：改用 `write` 覆盖或脚本 patch，
  改完必须 `grep` / `Select-String` 复核。
- 封道会引发急刹：P3 必须先 VSS 降速再 `setAllowed`。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数/路网几何 | `config/scenario.yaml` |
| 伤害系数、车队构成 | `config/damage_model.yaml` |
| 预算、处治单价、分级阈值 | `config/maintenance.yaml` |
| 四臂的 trigger/selection/预算倍数 | `config/strategies/*.yaml` |
