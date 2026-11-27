# 提交前清单

> 目的：把「过程记忆」和「交付物」分开。跑完这份清单，仓库里只剩可交付内容。

## 必须删除

- [ ] `.agent/`（整个目录：STATE / DECISIONS / WORKLOG / OPEN / COLDSTART）
- [ ] `AGENTS.md`
- [ ] `SUBMISSION_CHECKLIST.md`（删掉清单自己）

## 必须保留

- [ ] `docs/adr/` —— 6 篇正式决策记录，是交付物，答辩时直接引用
- [ ] `config/*.yaml` —— 参数留档，保证结果可复现
- [ ] 至少一次完整的 `outputs/runs/<run_id>/`（`run.db` + `manifest.json` 作为结果证据）

## 提交前检查

- [ ] `项目描述.txt` 内容已并入 `docs/requirements.md`，原文件可删（文件名是 GBK 乱码）
- [ ] 没有任何本机绝对路径：`grep -r "E:\\SUMO" src/ config/ docs/` 应为空
- [ ] `python -m pytest -q` 全绿
- [ ] README 的「快速开始」在干净环境（只装 requirements）能跑通
- [ ] `outputs/` 内没有超过 50 MB 的中间文件
- [ ] 随机种子、SUMO 版本、config_hash 已写入每次运行的 `manifest.json`
