# DECISIONS

> 追加式。编号永不复用。影响答辩的条目提升为 `docs/adr/NNNN-*.md`。
> 每条必须写"复议触发条件"，否则三个月后会变成没人敢动的祖训。

## D-001 数据库用 SQLite，一次运行一个文件

- 阶段：P0
- 背景：题目要求触发器 + 窗口函数 + 调度查询
- 选择：SQLite（WAL），`outputs/runs/<run_id>/run.db`
- 放弃：PostgreSQL/TimescaleDB —— 需本地服务，评审复现成本高
- 代价：无并发写；10,000 行量级完全够用
- 复议触发：单次运行超 100 万条 passage_event 且写入成为瓶颈

## D-002 损伤模型用 ESAL 四次方 + 单一校准旋钮

- 阶段：P0（公式）/ P1（校准）
- 选择：`Δh = scale_k·(W/8.16)^4·speed_factor·asset_factor`
- 放弃：线性/二次（量级不符）、MEPDG（无法标定）
- 代价：桥隧系数与速度项是经验占位
- 复议触发：单次重卡过桥伤害 > 5 点（会"瞬坏"）→ 改按 ESAL 累计
- 详见 `docs/adr/0002-damage-model.md`

## D-003 健康度只由触发器修改

- 阶段：P0
- 选择：Python 只 INSERT `passage_event`；扣血/分级/失效事件全在 `trg_passage_damage`
- 放弃：Python 里 `UPDATE edge_health SET health = health - ?`（简单但不可审计，
  且"DB-driven"主题要求决策在库里）
- 代价：调试 SQL 触发器比调试 Python 难；已用 `test_db_schema.py` 兜底
- 复议触发：若批量插入吞吐不达标（>10k 事件/秒时触发器开销显著）

## D-004 预测用 SQL 最小二乘外推

- 阶段：P0
- 选择：最近 k 个快照回归斜率 → `health / (−slope)`
- 放弃：LSTM/随机森林（样本不足、不可解释）、指数拟合（接近 0 时不稳定）
- 代价：对突发劣化无预测力
- 复议触发：Top-5 命中率 < 60%
- 详见 `docs/adr/0003-forecast-method.md`

## D-005 路网必须有平行辅路

- 阶段：P0
- 选择：`ring_with_relief`（环线 + 辅路 + 2 联络线）
- 放弃：单链高速（封道即死锁）
- 代价：需求要同时给主/辅路配流
- 复议触发：封道后主环线平均速度下降 < 5%（说明辅路太宽）
- 详见 `docs/adr/0005-network-topology.md`

## D-006 调度：SQL 排序 + Python 预算贪心

- 阶段：P0
- 选择：`scheduler.sql` 出 benefit/cost 排序，Python 只做预算与产能约束
- 放弃：纯加权打分（权重主观）、0/1 背包 DP（不可逐条解释）
- 代价：贪心非全局最优
- 复议触发：`priority_preventive` 的 LCC 反而高于 `uniform`
- 详见 `docs/adr/0004-scheduler-objective.md`

## D-007 指标口径：容量加权 + 时间积分

- 阶段：P0
- 选择：`uptime = 1 − Σclosed_lanes/Σlanes`，区间值做时间加权
- 放弃：边计数（1 车道辅路 = 3 车道主线，不合理）
- 代价：`edge_health` 冗余 `lanes`
- 复议触发：需要"用户感受口径"时补 `v_uptime_vkt`，不替换
- 详见 `docs/adr/0001-uptime-definition.md`

## D-008 规模口径：10,000 是过边次数

- 阶段：P0
- 选择：需求按 `target_edge_passes / segments / 12h` 反推（≈ 33 veh/h）
- 放弃：按 1 万辆车配流（实际过边会到 25 万，损伤与拥堵全部失真）
- 代价：路网显得很空，SAT 现象少
- 复议触发：`passage_event` 计数 ≠ 10,000 ± 5%
