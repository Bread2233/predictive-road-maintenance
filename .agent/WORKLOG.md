# WORKLOG

格式：`YYYY-MM-DD  Pn  [intent]/[result]  …`（追加，不倒序）

## 2026-11-27  P0  [intent]
按已确认架构建骨架：src/roadpms 七模块 + config + SQL + docs/adr + .agent。

## 2026-11-27  P0  [result]
建完并自检通过。

改动：
- `src/roadpms/` 七模块（common / cli / scenario / simulation / database / maintenance /
  analytics / dashboard）+ 5 个 CLI 入口
- `database/sql/`：001 表（14 张）、002 触发器（2 个）、003 种子、004 视图（5 个）、
  forecast / scheduler / kpi / run_summary
- `config/`：scenario / damage_model / maintenance + 3 个策略
- `docs/`：requirements、architecture、db_schema、methodology + ADR 0001–0007
- `tests/`：damage（含 actuator）、calibration、db_schema、integration CLI

验证：
- `python -m pytest -q` → 30 passed, 1 skipped, 5 deselected? 精确：29 passed + 1 skipped
- `roadpms-build --dry-run` → 25 段 × 2000 m = 50.00 km，20 资产，10,000 过边
- `roadpms-sim --dry-run` → 43,200 步，快照每 60 步，调度每 3,600 步
- `python -m roadpms.database.migrate --db outputs/runs/dev/run.db` → 14 表 / 5 视图 / 2 触发器

踩坑：
- `INSERT ... SELECT ... ON CONFLICT` 在 SQLite 解析失败 → 必须加 `WHERE true`
- `edit` 工具写入草稿但未落盘（多次 patch 丢失），改用 `write` 全量覆盖 + 脚本 patch，
  并用 `Select-String` 复核。**后续一律遵守这条。**

遗留：
- damage scale 未校准（P1c）
- 需求流量未用 SUMO 实测（P1b）
- `outputs/` 里只有一个空 dev.db 用于迁移自检，可删
