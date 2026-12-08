# 报告快照（可直接查看的结果）

`outputs/` 下的运行产物被 `.gitignore` 忽略（每次仿真都会重写）。这里放两份**已生成**
的一页 HTML，方便不装 SUMO、不跑仿真的人直接看结论：

| 文件 | 内容 | 生成命令 |
|---|---|---|
| [`comparison.html`](comparison.html) | 四臂主对比：汇总表 + 逐 seed 明细 + 6 张内联 SVG + 数据驱动结论 | `roadpms-report --compare --runs-dir outputs/runs --out outputs/comparison.html` |
| [`vkt-uptime.md`](vkt-uptime.md) | 车公里加权可用率复查：口径自检 + 四臂两口径对比 + 逐 seed | `roadpms-vkt --runs-dir outputs/runs --markdown docs/reports/vkt-uptime.md` |
| [`gradient.html`](gradient.html) | 资源梯度：预算 × 产能同乘 ×0.5/×1/×2 | `roadpms-gradient --seeds 42 43 44 45 46 47 48 49 50 51 --scales 0.5 1 2 --html outputs/gradient.html` |

两份 HTML 都是**单文件、零依赖**（CSS 与 SVG 全部内联），下载后双击即可；
`vkt-uptime.md` 是 `roadpms-vkt` 现场算出的 Markdown 表（口径自检 + 两种口径对比 + 逐 seed）。

数据来源：`docs/results.md` 对应的 **40 次主实验（4 臂 × 10 seed）** 与
**100 次梯度运行（3 臂 × 10 seed × 3 档 + A0 参考线）**，seed 42–51。
HTML 里的每个数字都是生成时从 `run.db` 现场算的，没有手工抄写；换 seed 重跑后
这两份快照会过期，以新生成的为准。

> 在线看（GitHub Pages）：
> <https://bread2233.github.io/predictive-road-maintenance/reports/comparison.html> ·
> <https://bread2233.github.io/predictive-road-maintenance/reports/gradient.html>
>
> GitHub 的文件页把 `.html` 当源码显示；也可以点 **Download raw file** 后本地打开。
