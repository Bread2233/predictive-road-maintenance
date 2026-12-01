# ADR-0016 预测复议：修好盲区，但 1000 步视野决定了它只能预警"已经在门口"的边

- **状态**：已采纳（`forecast.sql` 口径变更；`use_forecast` 删除）
- **日期**：2026-12-02
- **触发**：ADR-0003 的验收条款——"命中率 < 60% 触发复议"

## 发现 1：旧查询把"已经失效"的边藏了

P3a 结束时 `roadpms-forecast` 在 A3 的库上报"暂无风险边"，而那个库里躺着 10 条
`health = 0` 的边。原因是 `WHERE e.health > 0`：把"已经失效"排除在"最可能失效"之外。

语义上也说不通：Top-5 是给调度看的，一条已经断了的桥比任何"将要断"的桥都更该在榜上。

**修复**：新增 `risk_kind`，`failed`（health=0，`steps_to_failure=0`，排最前）与
`forecast`（仍健康但会归零）两类一起返回；`include_failed=0` 可只看后者（评估用）。

## 发现 2：健康度是台阶函数，600 s 斜率大多数时候恰好是 0

一次重卡过边约 −11.7 点，而快照间隔 60 s、`k_samples = 10`，窗口只有 600 s。
相邻重卡之间健康度**完全不变**，最小二乘斜率恰好为 0，于是
`steps_to_failure = health / 0 = ∞`，该边被 `dh_per_step < 0` 过滤掉。

实测（seed 42，horizon 1000 步，每 300 步评估一次）：

| run | 旧 recall | 旧 precision |
|---|---|---|
| do_nothing | 12.2% | 7.7% |
| reactive | 12.2% | 7.7% |
| uniform | 0.0% | 0.0% |
| priority_preventive | 3.7% | 2.6% |

对照基线"按当前健康度取最低 5 条"：recall **76–94%**。旧预测器被基线碾压。

**修复**：斜率取**长期车流损伤速率**为下限（ADR-0003 的"单调累积"假设在跳过程下
需要一个下限，否则平台 = 永不失效）：

```
traffic_rate  = Σ damage_delta / 已运行步数
loss_per_step = max(−dh_per_step, traffic_rate)
steps_to_failure = health / loss_per_step
```

物理含义：最近 10 分钟没车，不等于以后没车；按这条路长期的车流强度，它还会继续掉。
`rate_source` 列标出剩余寿命是按实测斜率还是按车流下限算的，报告里可审计。

修复后（同口径）：

| run | recall | precision | 提前量中位数 |
|---|---|---|---|
| do_nothing (3 seed) | 65–77% | 21–22% | ≈ 510 步 |
| uniform (3 seed) | 47–49% | 20–21% | ≈ 470 步 |
| priority_preventive (3 seed) | 32–41% | 14–22% | ≈ 480 步 |

## 发现 3：真正的瓶颈是视野，不是方法

1000 步 = 16.7 分钟。而健康度平均下降约 0.2 点/分钟（12 h 掉 160 点），
**从 50 点掉到 0 需要约 4 小时**。所以在 1000 步的视野里，能被预测到的边必然已经
在 `health < 4` 附近——此时"按健康度排序"当然也能抓到。

把视野放宽，命中率立刻上来（`do_nothing_s42`）：

| horizon | recall | precision | 提前量中位数 |
|---|---|---|---|
| 1,000 步 | 65.3% | 21.6% | 502 步 |
| 3,600 步 | 77.2% | 27.1% | 1,617 步 |
| 10,800 步 | 63.5% | 47.6% | 4,154 步 |

`priority_preventive_s42` 在 3,600 步时 recall 从 40.7% 升到 74.1%。
**ADR-0003 的 60% 验收线在 3,600 步视野下达成，在 1,000 步下只有不养护臂达成。**

## 决策

1. `forecast.sql` 采用"斜率 + 车流下限"，并返回 `failed` 类。
2. **`use_forecast` 从四臂配置中删除**。它在 1,000 步视野下是空操作：
   能进入视野的边（health < 4）早已低于 `min_health_to_repair`（55），
   A2/A3 的 `expected_loss` 本来就把它们排在前面。留一个不读的开关只会误导读者。
3. `forecast_horizon_steps` 保持 1,000（题目口径："未来 1000 步最可能失效的 Top 5"）。
4. 调度排序继续用 `expected_loss`（ADR-0014），不引入预测项。

## 后果

- 优点：预测查询不再说谎（已失效的边会出现），且给出了可解释的剩余步数；
  命中率有可复现的评估口径（`roadpms-forecast --evaluate`）。
- 代价：`priority_preventive` 的 recall（32–41%）低于基线（76–94%）。
  必须写进报告：**在 1,000 步视野下，"预测"没有跑赢"看健康度"**。
  原因是视野（16.7 min）远短于退化时间（4 h），不是拟合方法的问题。
- 复议触发：
  1. 若允许把视野放到 ≥ 3,600 步（1 h），把预测接进调度重新做 A3 vs A2；
  2. 若要真正的概率预测，用**复合泊松跳过程**（重卡到达率 × 单次损伤 vs 剩余健康度）
     算 `P(horizon 内失效)`，而不是对平台段做线性回归。

## 回归保护

- `test_forecast_shows_already_failed_edges`
- `test_forecast_uses_traffic_rate_when_slope_is_flat`
- `test_forecast_evaluation_scores_a_textbook_decline`
