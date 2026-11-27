# STATE

last_updated: 2026-11-27  session: 01   phase: P0（完成）
health: green

## 一句话现状

骨架已落地并通过自检：34 个测试（1 个 skip）、5 个 CLI 可运行、SQLite 14 表 + 5 视图 +
2 触发器可用，`roadpms-build --dry-run` 能按 50 km / 20 资产 / 10,000 过边的口径打印规划。
仿真主循环与路网生成仍是 NotImplemented（P1/P2）。

## 下一步（≤3 条，按顺序）

1. **P1a 路网**：`scenario/network_builder.py` 生成 nodes/edges/connections plain XML，
   调 netconvert 出 `network.net.xml`；校验 50.00 km、25 主段 + 辅路 + 2 联络线。
2. **P1b 需求**：`scenario/demand.py` 按 `estimate_vehicles_per_hour` 出 flows；
   跑一次 SUMO 空载，确认 43,200 步内累计过边 ≈ 10,000。
3. **P1c 校准**：用 `calibration.estimate_scale_k` 反解 `scale.truck_scale_k`，
   解锁 `test_truck_damage_within_calibrated_band`。

## 已知问题 / 正在踩的坑

- `scale.truck_scale_k` 仍是占位值（0.0050），`needs_calibration` 测试被 skip。
  在 P1c 之前，任何"失效次数"结论都不可信。
- 需求流量 34 veh/h 是反推值，尚未用 SUMO 实测过边数验证。
- `edit` 工具在本仓库出现"只写 draft 不落盘"的现象：改用 `write` 整文件覆盖或
  脚本化 patch，改完必须 `Select-String` 复核（见 WORKLOG 2026-11-27）。
- 封道会引发急刹（SUMO 已知行为）：P3 必须先 VSS 降速再 `setAllowed`。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数 | `config/scenario.yaml` |
| 伤害系数、车队构成 | `config/damage_model.yaml` |
| 预算、处治单价、分级阈值 | `config/maintenance.yaml` |
| 三种策略的排序开关 | `config/strategies/*.yaml` |
