# STATE

last_updated: 2026-12-07  session: 13   phase: 10 seed 复测完成（主实验 40 次 + 梯度 100 次）

health: green

**仓库**：https://github.com/Bread2233/predictive-road-maintenance （公开，CI 绿）
**站点**：https://bread2233.github.io/predictive-road-maintenance/ （GitHub Pages，docs/）
**标签 / 发布**：`v0.1.0`、`v0.2.0`（10 seed 复测，含结论撤回）

## 一句话现状

全链路通了：健康度 → 限速/封道（四臂都执行）→ 派工 → 完工回写 → 记成本 →
周期 LCC → 一页 HTML 报告 → **只读交互看板**。

主实验四臂 **10 seed**：可用率 **79.30 / 80.54 / 87.86 / 87.47%**，失效 15.6 / 15.6 / 10.0 / 10.0，
周期 LCC **$90,141 / $90,141 / $64,675 / $65,581 /(km·年)**。

资源梯度 100 次（3 臂 × 10 seed × ×0.5/×1/×2 + A0 参考线 10 次）跑完：
**排序在任何资源档上都没有收益，资源紧张时明确有害**。176 个测试通过。

三件交付物：

- `outputs/comparison.html`（四臂主对比）——零依赖、双击可看
- `outputs/gradient.html`（资源梯度）——同上
- `roadpms-dashboard`（交互看板，**可选依赖** `.[dashboard]`，只读）
- 结论汇总：`docs/results.md`；报告快照 `docs/reports/*.html`，看板截图
  `docs/images/dashboard-overview.jpg`

## 三层结论（写答辩直接用）

1. **养护值不值**：A0 → A2，周期 LCC 降 **28%**（$90.1k → $64.7k/(km·年)），
   可用率 +8.6 pp。钱账：局方花 15.8 M 换 31.7 M 负债减少（**2.00×**），净省 15.9 M。
   **值。** 三档资源下都成立（×0.5：72.7k vs 90.1k）。
2. **事后修行不行**：A1 与 A0 逐 seed 相同（10 seed 最大差 123 元），三档资源也是同一个数
   （$90,141）。多给资源只把同一笔钱从"负债"栏搬进"台账"栏——买到"早修"，不是"省钱"。
3. **按流量排序值不值**：**没有。** 基线档 A3 与 A2 在 **10/10 个 seed 上失效条数完全相同**，
   LCC +1.4%（6 胜 4 负、中位数 −1.0%）；×0.5 明确有害（**+6.9%**，9/10 更差，
   失效集合只有 3/10 相同）；×2 的 −1.3% 中位数为 0、7/10 更差，由 seed 44 单例驱动，
   **"资源充裕时排序更好"已撤回**（R-9 结案）。

## 下一步（≤3 条，按顺序）

1. 课程提交（若需要）：按 `SUBMISSION_CHECKLIST.md` A 节打 zip——删 `.agent/`、
   `AGENTS.md`、清单本身，保留 `docs/adr/`、`config/`、至少一次完整运行。
2. 可选（O-9 根治）：点对点 OD 需求，验证"流量排序"在真异质流量下是否显效——
   这是唯一可能反转结论 3 的改动，成本是重跑全部实验。
3. 可选（工程尾巴）：看板实时刷新（WAL 轮询 `kpi_timeseries`）；运行数 >200 时
   首屏扫描改读 `manifest.json` 索引。

## 对比实验的三个致命前提

1. **流量异质** ⚠️ 只有 2.02×（ADR-0010）。单向环线上每辆车过全部 25 段，
   这个结构决定了"按流量排序"难以显效——是局限，不是 bug。资源梯度进一步说明：
   资源紧张时它还会**反向**（ADR-0019）。
2. **校准是总开关** ✅ 15/20 资产失效，锚点 1.6 次（ADR-0011）
3. **窗口不截断收益** ✅ 已报告工单完工率（A1 3/8、A2 21.7/26.7、A3 23.3/28.3）

## 已知问题 / 正在踩的坑

- **LCC 的差异几乎全在"期末续建负债"**：用户成本只占 0.01%，"预防靠省延误回本"
  在本规模下不成立；收益来自少重建（ADR-0017）。报告不能套公路经济学的常规叙事。
- **R-5 已结案**：预算从不绑定（4 M 预算最高花 2.8 M），绑定的是施工队。
  梯度改成"预算 × 产能同乘"后才测得出东西（ADR-0019）。若将来改累计预算，
  需要重做一次纯预算梯度。
- **R-6 台阶状健康度**：单次重卡 ≈ 11.7 点，patch 只回 25 点，且动员 600 s 内还在掉。
  报告需说明这是四次方法则的粒度。
- **R-7 用户延误被高估**：静态路由让车排队爬完 10 km/h 的失效段，现实中司机会绕行。
  但用户成本只有几千元，打对折也不影响任何 LCC 结论。
- **seed 自由度不高**：需求是固定时刻表生成的（无随机数），seed 只影响 SUMO 内部随机性
  与 20 个桥隧抽样；失效条数只取三档（A0 15/16/17，A2/A3 9/10/11），周期 LCC 因此以
  3.6 M 为粒度跳变。10 个 seed 够做配对符号检验，撑不起小数点后的比较。
- **负债在 health = 0 处有跳变**：0.1 不欠钱、0 欠 3.6 M。本数据失效边都恰好是 0，
  没踩到；若引入部分失效，改成 `(1 − health/100) × replacement_cost` 的连续口径。
- **rebuild 单价是路面级**（1,800/m），`network_asset.replacement_cost` 是结构级
  （52,000/m），相差 29×。LCC 用前者（与台账同源）；×29 后排序不变（已校验）。
- **预测在 1,000 步视野下不如看健康度**（ADR-0016）：报告现场回放 do_nothing_s42
  得 65% vs 基线 94%（3,600 步 77% vs 88%）。平台段斜率 0、视野远短于退化时间。
- **封最右道会丢过边**（−4.93%，wrong lane 传送）。占道必须从最左封。
- **发车窗口必须按最坏策略留排空**（`departure_window_s` 25,200），否则零养护臂
  会因为"车没跑完"而少扣血、白占便宜。
- **不能开 SUMO 重路由**：无辅路容量约束时，降速边会被整段绕开，过边 6,452/10,000、
  失效 15→1（ADR-0015）。`_assert_scale` 会炸，属预期。
- **报告里的数字必须来自 DB**：`_conclusions` / `_forecast_rows` 都是现场算；
  抄 ADR 里的区间换个 seed 就变成假话（ADR-0018）。
- **梯度运行必须物理隔离**（`outputs/gradient/`）：`compare.py` 按 strategy 聚合，
  同策略的 3 个 scale 会被当成 3 个 seed 平均。`load_runs()` 自动发现时也会跳过
  `resource_scale != 1`（ADR-0019）。
- **`outputs/runs/` 只放主实验**：早期 `p2_a0` / `p2_a1` / `p2_full` 是调试运行
  （可用率 100%、LCC 0），已移到 `outputs/archive/p2/`；留在里面会把均值拉错。
- **看板只读**：全部 `readonly=True`，没有 INSERT/UPDATE。要改数据回仿真/调度
  （ADR-0020）；`dashboard/data.py` 也不能 import streamlit（CI 只装 `.[dev]`）。
- 事务边界是 1 个调度窗口（3600 步）：崩溃最多丢 1 h 事实。离线可接受。
- 主环线按**单向**建模（ADR-0009）；需求是**结构化**的（短环 + 全环），非真实 OD。
- 控制台脚本（`roadpms-*`）不在 PATH，等价写法 `python -m roadpms.cli.*` /
  `python -m roadpms.experiments.*`。
- **`edit` 工具在本仓库只写 draft 不落盘**：用 `write` 或脚本 patch，改完 grep 复核。
- `pytest -q` 因 `addopts = "-q"` 变成 `-q -q`，**不打印汇总行**；要看总数用
  `python -m pytest`（不带 `-q`）。没装 `.[dashboard]` 时 176 → 173（3 个冒烟 skip）。
- PowerShell 里 SUMO 的 stderr 会变成 NativeCommandError，跑批退出码可能是 1
  而实际全部完成——**以输出表/DB 为准**，别只看 `$LASTEXITCODE`。

## 关键参数位置

| 想改什么 | 改哪里 |
|---|---|
| 规模/时长/资产数/路网几何/发车窗口 | `config/scenario.yaml` |
| 快照/KPI 间隔、规模容差 | `config/scenario.yaml#simulation` |
| 短环份额与起点（流量异质） | `config/scenario.yaml#demand.short_loop` |
| 动态重路由开关（默认关，见 ADR-0015） | `config/scenario.yaml#routing` |
| 伤害系数、车队构成、校准目标 | `config/damage_model.yaml`（`scale` / `fleet` / `calibration`） |
| 预算、产能、处治单价、工单工期、施工区、预测视野 | `config/maintenance.yaml` |
| 资源梯度系数（预算 × 产能同乘） | `config/maintenance.yaml#budget.resource_scale` |
| 折现率、分析期、用户成本单价（LCC） | `config/maintenance.yaml#cost_model` |
| 四臂的 trigger/selection/预算倍数 | `config/strategies/*.yaml` |
