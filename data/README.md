# data/

生成的输入数据。除 `assets/` 的资产登记外都可以由 `roadpms-build` 重新生成。

| 目录 | 内容 | 是否入库 |
|---|---|---|
| `network/` | `network.nod.xml` / `.edg.xml` / `.con.xml` / `network.net.xml` / `scenario.sumocfg` | 只保留手写的 plain XML；`*.net.xml` 由 .gitignore 排除 |
| `demand/` | `demand.rou.xml`（vType + flow） | 同上 |
| `assets/` | `assets.csv`（20 个桥/隧登记） | 是（小文件，便于复现） |
| `cost/` | 单价目录（如需从 config 外置） | 是 |

> 说明：`data/network/*.net.xml` 不提交，是因为它由 `netconvert` 确定性生成；
> 提交它反而会导致"改了 plain XML 却仍跑旧路网"的经典事故。
