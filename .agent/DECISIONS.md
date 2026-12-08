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

## D-013 养护执行语义：安全底线四臂共用，产能=同时在场
- 阶段：P3a
- 选择：`failure_actuator` 四臂都执行（含 A0）；工单三态 + 600 s 动员；
  产能 = `max_orders − 未完工工单数`；预算记承诺额；施工占道从**最左**封、只封到剩 1 车道
- 放弃：把 A0 的限速也关掉（等于"桥塌了还让车 100 km/h 冲过去"，是造假）；
  按"每窗口下单数"算产能（rebuild 4 h 会同时开 12 个工作面）；
  封最右道（wrong lane 传送，过边丢 4.93%）
- 代价：12 h 内 rebuild 完工率天然低，必须同时报告下发/完工/超时
- 复议触发：全封（P3b）上线后若过边计数偏离 > 1%，回到占道策略
- 详见 `docs/adr/0013-maintenance-execution.md`

## D-014 排序目标：收益/成本比 → 期望损失
- 阶段：P3a（ADR-0004 的复议触发被命中）
- 选择：`expected_loss = (100−health)/100 × passes`；成本只做可行性约束
- 放弃：`benefit_cost`（预算不绑定时除以成本 → 系统性回避 rebuild，
  实测给 53 分的边打补丁、任 10 条边烂到 0）
- 代价：A3 与 A2 差异变小，且在单向环线上无额外收益（可用率 −0.95 pp）
- 复议触发：需求换成点对点 OD，或可用率改成车公里加权（ADR-0001 复议条件）
- 详见 `docs/adr/0014-priority-objective.md`
## D-015 动态绕行：评估后不启用（规模口径优先）
- 阶段：P3b
- 选择：`routing.enabled: false`（保留 `<routing>` 开关做对照）；`work_zone.allow_full_closure: false` 维持
- 放弃：SUMO rerouting device。无失效时它无害（10,000 过边 / 0 传送），
  但与健康度降速叠加后变成正反馈：降级 → 绕行 → 少扣血 → 不降级。
  实测 do_nothing 过边 6,452/10,000（−35.5%）、失效 15 → 1
- 放弃：把"全封"当失效响应。绕辅路 134 s vs 10 km/h 爬行 720 s，全封会奖励"不修"
- 代价：用户延误被高估（R-7）——静态路由让车排队爬完，现实中会绕行
- 复议触发：辅路加容量/排队模型 + 路径选择模型；或需求换成点对点 OD（O-10）
- 详见 `docs/adr/0015-rerouting-scale.md`
## D-016 预测：修好盲区，但不接调度（视野决定上限）
- 阶段：P4（ADR-0003 的验收条款被命中：命中率 < 60%）
- 选择：`forecast.sql` = 斜率 + 长期车流损伤速率下限；返回 `risk_kind`（failed/forecast）；
  `use_forecast` 从四臂配置删除；调度继续用 `expected_loss`
- 放弃：把预测接进候选集。1,000 步视野内能预警的边（health < 4）本来就低于
  `min_health_to_repair`（55），接进去是空操作
- 数据：1,000 步 recall 32–77%（基线"按健康度"76–94%）；3,600 步 recall 74–81%
- 代价：`priority_preventive` 的预测 recall（32–41%）低于基线，必须写进报告
- 复议触发：horizon 放到 ≥ 3,600 步并重跑 A3 vs A2；或改用复合泊松跳过程算失效概率
- 详见 `docs/adr/0016-forecast-revisited.md`
## D-017 LCC 年化：台账 + 期末续建负债，CRF(5%, 20 年)
- 阶段：P7a（解决 O-8）
- 选择：`周期 LCC = 局方 + 用户 + Σ(health=0 的边 × rebuild 单价)`；年化 = 周期 LCC × CRF；
  单价用 `treatment_catalog.rebuild`（与 cost_ledger 同源），资产价值只作存量指标单独报告
- 放弃：只累加 `cost_ledger`。那样 do_nothing 局方成本 = 0，LCC 7.8 k，
  会得出"跑到报废最省"；它只是把 15 条边的重建账单留在了窗口之外
- 放弃：按墙钟 8760/12 外推。12 h 是加速试验，外推会得到 110 亿/年的荒谬值；
  锚点改用"一个窗口 = 一个养护周期"（不养护臂在窗口内让 15/25 条边归零）
- 数据：A0 $90,526、A1 $90,526（零和）、A2 $62,659、A3 $64,874 /(km·年)；
  rate 3–7% × N 10/30 年 9 组组合排序完全一致
- 代价：用户成本只占 0.01%，"预防靠省延误回本"的叙事在本规模下不成立；
  收益来自少重建。报告必须这样写
- 详见 `docs/adr/0017-lcc-annualization.md`
## D-018 报告层：零依赖内联 SVG + 结论由数据生成
- 阶段：P5
- 选择：`analytics/plots.py` 手写分组柱 / 堆叠柱 / 折线，返回 `<svg>` 字符串，
  直接拼进一页 HTML；结论由 `_conclusions()` 从聚合结果算出，缺臂时降级不编造
- 放弃：matplotlib。报告是交付物，评审不该先 `pip install -e .[report]`；
  SVG 是文本，可 diff、可用 xml.etree 做回归测试、CI 不需要图形后端
- 放弃：把 ADR-0016 的命中率区间抄进报告。换个 seed 就对不上；改为现场回放
  `evaluate_forecast()`（约 4 s/视野，只跑参考臂）
- 数据：可用率 79.50/80.73/88.59/87.65%，周期 LCC 56.41/56.41/39.04/40.42 M；
  预测 1,000 步 65% vs 基线 94%（−29 pp）、3,600 步 77% vs 88%
- 代价：`_nice_max` / `_text_width` 这类坐标算术要自己维护；图种类超过 5 种时
  应重新评估是否引 matplotlib
- 详见 `docs/adr/0018-report-layer.md`
## D-019 资源梯度：预算与产能同乘，单独目录聚合
- 阶段：P7b（回答 R-5）
- 选择：梯度扫"资源规模"= 预算 × m 且 施工队 × m（`budget.resource_scale`）；
  运行写到 `outputs/gradient/`，按 (strategy, scale) 聚合
- 放弃：只扫预算。R-5 已实测预算从不绑定（4 M 预算最高花 2.8 M），曲线会是平的，
  测的是一个没被用到的约束
- 放弃：把梯度运行放进 `outputs/runs`。`compare.py` 按 strategy 聚合，
  3 个 scale 会被当成 3 个 seed 平均，表还是那张表、数字全错
- 附带：产能下限 1 支（否则该臂退化成 do_nothing，出现两条重合的线）；
  ×1 档必须逐项复现主实验（已核对 reactive_s42 一致）
- 代价：×0.5 时反应式付不起 rebuild（2 M < 3.6 M），那一档读作"资源不足的下界"
- 详见 `docs/adr/0019-resource-gradient.md`

## D-020 看板：只读、数据层与 UI 分层、可选依赖
- 阶段：P6
- 选择：`dashboard/data.py` 只读 SQL（不 import streamlit / pandas）+ `dashboard/app.py`
  Streamlit 排版 + `cli/dashboard.py` 启动器；`pip install -e .[dashboard]` 才装 UI 依赖
- 放弃：在 `app.py` 里直接写 SQL。Streamlit 脚本没法进 pytest，SQL 一旦只存在于
  脚本里就没人测；分层后 18 个数据层测试 + 3 个 AppTest 渲染冒烟能覆盖真实路径
- 放弃：让看板能改库 / 下工单。决策只有一条路径（SQL 调度器）；看板写库会出现
  第二条不进 `cost_ledger`、不受预算约束的路径，审计立刻失效
- 口径：LCC 走 `cycle_lcc`、工单走 `order_stats`、负债走 `backlog.sql`、对比走
  `load_runs`——看板不另算一遍，否则同一张表出现两个数
- 附带：`discover_runs()` 先按时间倒序，再稳定地把主实验排在梯度前（默认打开主实验）；
  `--check` 在未装 streamlit 时也返回 0，CI 用它验证数据层契约
- 代价：没有实时刷新、不能离线分发（要看图仍需浏览器 + streamlit 会话）；
  运行数 > ~200 时首屏扫描变慢，届时改读 `manifest.json`
- 详见 `docs/adr/0020-dashboard.md`

## D-021 复测扩到 10 个 seed，并撤回"资源充裕时排序更好"
- 阶段：发布后加固（session 13）
- 触发：R-9 写着"×2 档的 A3 优势只有 1 例，要写这句先补到 ≥10 个 seed"；
  R-2 也只跑了 3 个 seed
- 做法：主实验 `--seeds 42…51`（40 次）+ 资源梯度同 seed（100 次）。先做两处前置校验：
  ① 11-30 主实验与 12-02 梯度 `x1` 同 seed 指标逐位相同（配置未漂移）；
  ② 现场重跑 `do_nothing_s42` 与库里那份**到分相同**（确定性）。已完成的运行由
  `_is_finished` 自动跳过，不重跑
- 结论变化：
  - A0→A2 由 −31% 改为 **−28%**（原 3 个 seed 恰好对 A2 偏有利）
  - A3−A2 由 +3.5% 改为 **+1.4%**（6 胜 4 负、中位数 −1.0%）——符号不稳定，
    但**失效条数 10/10 个 seed 完全相同**，"排序无事可做"有了直接证据
  - 梯度由 +11.4/+3.5/−5.1 改为 **+6.9/+1.4/−1.3**；×2 的负均值中位数 0.0%、
    7/10 更差、由 seed 44 单例驱动 → **撤回"资源充裕时排序更好"**
  - A1≡A0 从"3 个 seed 相等"升级为"10 个 seed 最大差 123 元"的恒等式证据
- 保留：ADR-0006/0013/0014/0017/0018/0019 里的 3 seed 表**不改数字**，只加
  「10 seed 复测」小节——ADR 是决策时的快照，改表会让历史看起来比实际更干净
- 代价：单次 46 s × 140 次 ≈ 1.8 h 机时；`docs/reports/*.html` 与全部引用数字重新生成
- 详见 `docs/results.md`（§1 / §2 / §6）

## D-022 新增第二口径（车公里加权可用率），不改主口径
- 阶段：发布后加固（session 14）
- 触发：ADR-0014 的复议条件之一——"可用率改用车公里加权口径"从未实测；
  它是结论 3 最容易被质疑的地方（度量选了车道等权）
- 做法：
  - 主口径不动（题目要 Network Uptime）；新增 `uptime_vkt = 1 − Σclosed·w/Σlanes·w`，
    `w` = **计划**过边数（实测值含"越烂越少车"的内生性）
  - 封道车道数从 `edge_health_history + work_order + treatment_catalog` 重放，
    并与 `kpi_timeseries` 对账（偏差 3.3e-07 = 只剩 ROUND 误差）
  - 交付 `roadpms-vkt` + 对比页多两列；`load_run` 加 `uptime_vkt_pct`（算不出为 None）
- 结论：**换口径不翻盘**。A3 − A2 由 −0.40 pp 变 −0.46 pp，10/10 个 seed 同号；
  A0→A2 由 +8.56 pp 变 +9.55 pp（口径对"养护值不值"更有利）
- 机制（写进 ADR）：40 次运行里低流量边 0 次失效；负债与流量无关；
  施工占道也在忙边上。→ `health` 已是累积损伤的充分统计量，流量信息已被吸收
- 保留：点对点 OD 仍未做，但 ADR-0021 写明"单改需求不会反转"及其理由
- 代价：`load_run` 每次多读一遍 history（40 次运行约 9 s）
- 详见 `docs/adr/0021-traffic-weighted-uptime.md`、`docs/results.md` §1.1
