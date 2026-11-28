# data/

输入数据。除 `assets/` 的资产登记外都可以由 `roadpms-build` 重新生成。

| 目录 | 内容 | 何时出现 | 是否入库 |
|---|---|---|---|
| `network/` | `network.nod.xml` / `.edg.xml` / `.con.xml` / `network.net.xml` / `scenario.sumocfg` | P1 运行 `roadpms-build` 后 | 只提交手写的 plain XML；`*.net.xml` 被 `.gitignore` 排除 |
| `demand/` | `demand.rou.xml`（vType + flow） | P1 | 否（生成物） |
| `assets/` | `assets.csv`（20 个桥/隧登记） | P1 | 是（小文件，便于复现） |
| `cost/` | 单价目录（如需从 config 外置） | 可选 | 是 |

> P1 之后已生成 `network/`（plain XML + net.xml + sumocfg）与 `demand/demand.rou.xml`；
> `*.net.xml`、`*.rou.xml`、`*.sumocfg` 被 `.gitignore` 排除，用 `roadpms-build` 重新生成。

> `*.net.xml` 不提交，是因为它由 `netconvert` 确定性生成；
> 提交它反而会导致"改了 plain XML 却仍跑旧路网"的经典事故。
