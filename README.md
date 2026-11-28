# Predictive Road Maintenance & Asset Management

用 **SUMO + TraCI + SQLite** 模拟高速公路网在重载交通下的**累积损伤**，并让数据库本身承担
三件事：**扣血（触发器）**、**预测（窗口函数 + 回归）**、**派工（优先级 + 预算约束）**。

> 一句话卖点：决策逻辑写在 SQL 里，Python 只做搬运。所以"为什么修这条路"永远可查询、可审计、可复算。

## 规模口径（题目给定，见 `docs/requirements.md`）

| 维度 | 目标值 | 落在哪个配置键 |
|---|---|---|
| 路网总长 | 50 km | `scenario.network.target_length_km` |
| 桥隧资产 | 20 个 | `scenario.assets.count` |
| 累计过边 | 10,000 次（**不是** 10,000 辆车） | `scenario.simulation.target_edge_passes` |
| 仿真窗口 | 43,200 s（12 h 加速窗口） | `scenario.simulation.duration_s` |
| 评估指标 | 网络可用率 %、健康方差、全寿命成本 | `docs/adr/0001`、`0006` |

## 架构

```
config/*.yaml ──┐
                ▼
        ┌───────────────┐   TraCI 边订阅差分    ┌──────────────────────────────┐
        │ scenario  M1  │──────────────────────▶│ simulation  M2               │
        │ 50km 环线+辅路│                       │ step ─▶ passage_event 批量插入│
        │ 20 桥/隧资产  │◀──────────────────────│ TraCI 状态 ◀─ actuator 状态机 │
        └───────────────┘   net.xml / rou.xml  └──────────────┬───────────────┘
                                                               │ 唯一事实来源
        ┌──────────────────────────────────────────────────────▼───────────────┐
        │ database  M3 (SQLite, WAL)                                           │
        │  passage_event ──触发器──▶ edge_health ──▶ failure_event              │
        │  views: v_edge_risk / v_top5_at_risk / v_maintenance_candidates        │
        └───────▲──────────────────────────────────────────▲───────────────────┘
                │ 每步查 Top5                              │ 每窗口派工
        ┌───────┴────────┐                       ┌─────────┴──────────────┐
        │ analytics  M5  │                       │ maintenance  M4        │
        │ uptime/variance│                       │ 优先级 + 预算贪心      │
        │ LCCA + 报告    │                       │ work_order / cost_ledger│
        └────────────────┘                       └────────────────────────┘
                │                                          │
        ┌───────▼──────────┐                    ┌──────────▼─────────┐
        │ dashboard  M6    │                    │ experiments  M7    │
        │ Streamlit（后置）│                    │ 四臂对比跑批       │
        └──────────────────┘                    └────────────────────┘
```

## 快速开始

```powershell
# 0) 环境（SUMO 1.26 已在 PATH，SUMO_HOME 已设置）
python -m pip install -e ".[dev]"

# 1) 自检：不启动 SUMO，只打印将要生成的场景
roadpms-build --dry-run

# 2) 建 schema（幂等）
python -m roadpms.database.migrate --db outputs/runs/dev/run.db

# 3) 测试
python -m pytest -q

# 4) 四臂对比（P2 之后才有数据；零养护为基线）
roadpms-compare --runs-dir outputs/runs --reference do_nothing
```

> 若控制台脚本不在 PATH（Windows 用户级安装常见），等价写法：
> `python -m roadpms.cli.build_scenario --dry-run`、
> `python -m roadpms.cli.run_sim --strategy priority_preventive`、
> `python -m roadpms.cli.forecast <run.db>`、`python -m roadpms.cli.report <run.db>`。

## 目录结构

```
config/                 可调参数（唯一数字来源，文档只引用键名）
src/roadpms/
  common/               配置加载 / 路径 / 日志 / 枚举
  cli/                  5 个命令行入口
  scenario/    M1       路网、资产、需求、伤害系数校准
  simulation/  M2       TraCI 主循环、边订阅、损伤模型、失效执行器
  database/    M3       schema.sql、连接池、DAO、SQL 查询库
  maintenance/ M4       调度器、工单执行、成本模型
  analytics/   M5       KPI、LCCA、绘图、报告
  dashboard/   M6       Streamlit 看板（可选依赖）
experiments/   M7       策略对比跑批
docs/adr/               正式架构决策记录（交付物）
.agent/                 过程记忆（提交前删除，见 SUBMISSION_CHECKLIST.md）
```

## 当前状态

**P0 — 骨架完成**：49 个测试通过（1 个 skip 等校准）、5 个 CLI 可用、
14 张表 / 5 个视图 / 2 个触发器、场景规划与**四臂对比实验**（`do_nothing` /
`reactive` / `uniform` / `priority_preventive`）定义就绪。
下一步 P1：生成 50 km 路网与需求，并反解伤害系数。
逐阶段进度见 `.agent/STATE.md`。

## 许可与致谢

借用/参考的开源项目清单与许可注意事项见 `docs/adr/0007` 与 `docs/requirements.md`。
