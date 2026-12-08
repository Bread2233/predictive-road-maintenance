# 提交前清理

> 目的：把「过程记忆」和「交付物」分开。
> **课程提交**和 **GitHub 公开项目**是两件事，按下面的分支处理。

## A. 课程提交（zip / 只交可交付内容）

- [ ] 删除 `.agent/`（STATE / DECISIONS / WORKLOG / OPEN / COLDSTART）
- [ ] 删除 `AGENTS.md`
- [ ] 删除本文件
- [ ] 保留 `docs/adr/`（21 篇正式决策记录，答辩直接引用）
- [ ] 保留 `config/*.yaml`（参数留档，保证可复现）
- [ ] 至少保留一次完整运行：`outputs/runs/<run_id>/run.db` + `manifest.json`

## B. GitHub 公开项目

- [x] **保留** `.agent/` 与 `AGENTS.md`（工程过程记录，见 README 对应章节）
- [x] `LICENSE` 存在（MIT）
- [x] CI 绿（`.github/workflows/ci.yml`，3.11 / 3.12 / 3.13 + dashboard）
- [x] README 顶部徽章与实际一致（测试数、Python 版本）
- [x] 建仓后把 `OWNER/REPO` 填进 README 的 CI 徽章
- [x] CI 绿：https://github.com/Bread2233/predictive-road-maintenance/actions/workflows/ci.yml
- [x] 报告在线预览可用（GitHub Pages）：`reports/comparison.html` / `reports/gradient.html`
      · 另一份结论 `reports/vkt-uptime.md`（换口径复查，ADR-0021）

仓库：https://github.com/Bread2233/predictive-road-maintenance

> 注意：`.agent/` 已经在 git 历史里。如果课程提交要求"仓库里完全没有"，
> 删文件不够，需要交 zip 或重写历史；两种方式互不影响。

## C. 两种提交都要检查

- [x] `python -m pytest` 全绿（当前 182 passed；未装 `.[dashboard]` 时 3 个渲染冒烟
      自动 skip → 179。注意 `-q` 会被 `addopts` 叠成 `-q -q`，汇总行不打印）
- [x] `roadpms-build --dry-run` 输出 50.00 km / 20 资产 / 10,000 过边
- [x] 四条策略的 `roadpms-sim --dry-run` 都能跑（`do_nothing` 预算为 0）
- [x] 没有本机绝对路径：`grep -r "E:\\SUMO" src/ config/ docs/` 应为空
- [x] `outputs/` 内没有超过 50 MB 的中间文件
- [x] 随机种子、SUMO 版本、config_hash 写入每次运行的 `manifest.json`
      （`simulation/manifest.py`；`finish_run` 之后写，内容全部从 DB 读）
- [x] `roadpms-report --compare` 能生成 `outputs/comparison.html`（6 张内联 SVG，零依赖）
- [x] `roadpms-dashboard --check` 退出码 0（未装 streamlit 也应通过，验证数据层）
- [x] `项目描述.txt` 内容已并入 `docs/requirements.md`（原文件已删除；
      GitHub 上文件名与内容都是正常 UTF-8）
