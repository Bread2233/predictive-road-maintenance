# STATE

last_updated: 2026-11-28  session: 02   phase: P0.1（完成）
health: green

## 一句话现状

骨架 + 四臂实验设计已落地：50 个测试通过（1 个 skip 等校准）、5 个 CLI 可运行、
SQLite 14 表 / 5 视图 / 2 触发器、`do_nothing` 基线已接入对比链路。
仿真主循环、路网生成、伤害校准仍是 NotImplemented（P1/P2）。

## 下一步（≤3 条，按顺序）

1. **P1a 路网**：`scenario/network_builder.py` 生成 nodes/edges/connections plain XML，
   调 netconvert 出 `network.net.xml`；校验 50.00 km、25 主段 + 辅路 + 2 联络线。
2. **P1b 需求（含流量异质性）**：`scenario/demand.py` 按 `estimate_vehicles_per_hour`
   出 flows。**必须让边流量有差异**（例如 40% 车走 10 条边的短环、60% 走全环），
   否则 A2 与 A3 的排序几乎相同，"按流量排序"这个论点会因为没有方差而失效。
3. **P1c 校准**：用 `calibration.estimate_scale_k` 反解 `scale.truck_scale_k`，
   目标每个资产在窗口内失效 1–2 次；解锁 `test_truck_damage_within_calibrated_band`。

## 对比实验的三个致命前提（跑 P7 之前必须成立）

1. **流量异质**：25 条边流量若相同，`priority_score` 退化成只看健康度，
   A3 ≈ A2，核心论点无法证明。
2. **窗口不截断收益**：`rebuild` 需 4 h、窗口 12 h。必须报告**工单完工率**，
   否则"预防性"会因工期被冤枉。
3. **校准是总开关**：伤害太弱 → 四臂全不失效；太强 → 全坏。两种情况下四臂曲线重合。

## 已知问题 / 正在踩的坑

- `scale.truck_scale_k` 仍是占位值（0.0050），`needs_calibration` 测试被 skip。
- 需求流量 34 veh/h 是反推值，尚未用 SUMO 实测过边数验证。
- **`edit` 工具在本仓库只写 draft 不落盘**：改用 `write` 整文件覆盖或脚本化 patch，
  改完必须 `grep` / `Select-String` 复核（见 WORKLOG）。
- 封道会引发急刹（SUMO 已知行为）：P3 必须先 VSS 降速再 `setAllowed`。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数 | `config/scenario.yaml` |
| 伤害系数、车队构成 | `config/damage_model.yaml` |
| 预算、处治单价、分级阈值 | `config/maintenance.yaml` |
| 四臂的 trigger/selection/预算倍数 | `config/strategies/*.yaml` |
