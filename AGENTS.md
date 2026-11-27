# Road Predictive Maintenance — Agent Entry

SUMO + TraCI + SQLite 的高速公路预测性养护仿真
（50 km / 20 桥隧 / 10,000 次过边 / 43,200 s）。

## 开工前必读

1. `.agent/STATE.md` —— 现在在哪、下一步 3 件事
2. `.agent/OPEN.md` —— 未决问题与当前假设（假设变了必须回写）

## 不变量（要改先写 DECISIONS.md）

- 决策逻辑用 SQL 表达（触发器 / 窗口函数），Python 只做编排
- 数字只写在 `config/*.yaml`，文档只引用键名，不重复数值
- 路网必须有平行辅路：任何单点封路都要存在替代路径
- 规模口径是 10,000 次「过边」，不是 10,000 辆车
- uptime / variance / LCC 的定义以 `docs/adr/0001`、`0006` 为准
- 不写死本机路径；SUMO 位置一律经 `roadpms.common.paths.sumo_home()` 解析

## 常用命令

```powershell
python -m pytest -q
roadpms-build --dry-run
roadpms-build --config config/scenario.yaml
roadpms-sim --strategy priority_preventive
roadpms-forecast outputs/runs/latest/run.db
roadpms-report outputs/runs/latest
```

## 收工前（每次会话结束必做）

1. `.agent/WORKLOG.md` 把 `[intent]` 补成 `[result]`（改动 / 验证命令与结果 / 遗留）
2. 覆盖 `.agent/STATE.md`
3. 有新决策 → `.agent/DECISIONS.md` 追加 `D-xxx`；影响答辩的 → 提升为 `docs/adr/`
