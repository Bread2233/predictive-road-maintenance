# ADR-0007 第三方代码 / 数据的引用与许可

- **状态**：已采纳（P0 调研结论）
- **日期**：2026-11-27

## 背景

没有任何现成仓库完整实现"按载重扣道路健康 + SQL 触发器 + SQL 预测 + SQL 调度"。
可用的是零件，必须逐项确认许可，避免把 GPL 代码拷进交付物。

## 调研结论与用法

| 来源 | 借用内容 | 许可 | 用法 |
|---|---|---|---|
| [eclipse-sumo/sumo](https://github.com/eclipse-sumo/sumo) | TraCI / netconvert / netgenerate 的 API 用法 | EPL-2.0 | 只调 API，不复制源码 |
| [DigitalTwin_GenevaMotorway](https://github.com/SiLab-group/DigitalTwin_GenevaMotorway) | "SUMO ↔ SQL 双写"的工程范式、高速公路网组织方式 | **GPL-3.0** | **只看设计，不拷代码** |
| [AgentSUMO](https://agentsumo.readthedocs.io/en/latest/database/index.html) | SUMO XML → SQLite 的 `edge_info/edge_metrics` 表设计 | 待核对 | 仅借鉴表结构思路 |
| [urban-digital-twin-Traffic-with-Sumo](https://github.com/Muhammadusmanmalik701/urban-digital-twin-Traffic-with-Sumo) | 事故封边 + 级联重路由 + 指标面板 | 待核对 | 借鉴执行器思路 |
| [SUMO_LLM_Agent](https://github.com/xuyimingxym/SUMO_LLM_Agent) | `traci.edge.setDisallowed` + `rerouteTraveltime` 片段 | MIT | 可改造使用（需署名） |
| [SUMO_Emissions](https://github.com/Ahp06/SUMO_Emissions) | "阈值 → 基础设施动作"的同构范式 | 参考 | 借鉴结构，不拷代码 |
| [Pavement-Design-App](https://github.com/GitsSaikat/Pavement-Design-App) | LCCA 模块的科目划分与折现写法 | MIT | 可移植（需署名） |
| [AssetFox](https://github.com/DOT-AssetManagement/AssetFox) | 资产全生命周期与预算分配的思想 | 参考 | 只借鉴算法概念 |
| [PavementConditionAssessment](https://github.com/Karl-Keller/PavementConditionAssessment) | ASTM D6433 PCI 衰减曲线（备选模型） | 参考 | 目前未使用 |

## 决策

1. **不整包复用任何仓库**；本项目自研的核心是"SQL 承担决策"这一层。
2. GPL-3.0 来源（Geneva DT）**只读设计，不复制代码**；如需引用其网络数据，
   单独申请许可或改用自建路网。
3. 若最终移植 MIT 代码片段（如 LCCA 公式），在文件头注明来源与许可。

## 后果

- 交付物只依赖 SUMO（EPL）与 PyYAML（MIT），许可风险低。
- 答辩时若被问"这是不是抄的"，可以指出：检索到的仓库都没有把
  "损伤扣减 / 预测 / 派工"三者放进数据库，本项目的差异点就在此。
