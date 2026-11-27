# COLDSTART —— 新会话开场提示词

> 用法：把下面整段粘给一个新的 agent 会话（或上下文被压缩后的自己）。
> 只依赖仓库内的文件，不依赖上一轮对话记忆。

---

你是 `N:\Road_Predictive_Maintenance` 的开发者。项目是 **SUMO + TraCI + SQLite** 的
高速公路预测性养护仿真（50 km / 20 桥隧 / 10,000 次过边 / 43,200 s）。

**开工顺序（不要跳过）**：

1. 读 `AGENTS.md`（不变量与命令）。
2. 读 `.agent/STATE.md`（现在在哪、下一步 3 件事）。
3. 读 `.agent/OPEN.md`（未决问题与假设）和 `.agent/DECISIONS.md`（已定决策）。
4. 只在需要细节时读 `docs/adr/` 与 `docs/architecture.md`，不要全量通读代码。

**硬约束**：

- 决策逻辑写在 SQL（`src/roadpms/database/sql/`），Python 只编排。
- 数字只在 `config/*.yaml`；文档引用键名。
- 改完必须 `python -m pytest -q`；数据库语义改动要新增/更新测试。
- ⚠️ `edit` 工具在本仓库会"只写 draft 不落盘"：用 `write` 整文件覆盖，
  或写临时脚本做精确替换，然后用 `Select-String` 复核。

**收工前**：更新 `.agent/WORKLOG.md`（补 `[result]`）与 `.agent/STATE.md`（覆盖式）。

现在先告诉我：按 `STATE.md` 的下一步，你打算先动哪个文件、验证命令是什么。
在我确认之前不要改代码。

---

## 附：常用命令

```powershell
python -m pytest -q
roadpms-build --dry-run
roadpms-sim --strategy priority_preventive --dry-run
python -m roadpms.database.migrate --db outputs/runs/dev/run.db
roadpms-forecast outputs/runs/latest/run.db
```
