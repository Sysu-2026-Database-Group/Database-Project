# 第 14 周结果与证据

完整叙事见 [第 14 周结果文档](../../../docs/reports/report-week-14.md)（v1 → v6 逐版证据与分析）。

本周共跑 6 个版本、每版 3 次（正式 18 次），另有 3 组过程探测（`probe5`、`probe5b`、`probe5c`）不计入正式统计。模板与问题集在 `db/week-14/`。

## 1. 结论摘要

```text
最终模板 v6：三次 60/60；正确性与展示细节同时达标
两轮主对比 v1 → v2：Q18 整型截断被 CAST 规则修复，稳定复现
Q16/Q17 的粒度问题在 v4/v5 收敛；Q14 的状态口径在 v5 收敛；展示细节在 v6 收敛
温度 0 仍有方差：同一模板重跑，约一半题目 SQL 不同，但 v5/v6 三次结果全对
```

## 2. 目录结构

| 路径 | 内容 |
| --- | --- |
| `round1/`、`round1-rerun1/`、`round1-rerun2/` | v1 三次：20 SQL + meta + checks |
| `round2*/`、`round3*/`、`round4*/`、`round5*/`、`round6*/` | 各版三次，命名同上 |
| `probe5*/`、`probe5b*/`、`probe5c*/` | v5 过程探测（不同措辞/反例），不计入正式 |
| `roundN-analysis.md` | 各轮分析：环境、逐题对比、失败归因 |
| `reproducibility.md` | 六版十八次总表、稳定/偶发分类、方差、结论 |
| `v2-review.md` | v2 的小毛病清单与 v3 建议（v3 未采用） |
| `screenshots/v1/` | 12 张代表性截图（L 2 / M 2 / H 8） |
| `screenshots/v2/` | Q18 修复截图（1.3333 / 50.13） |
| `screenshots/v4/` | Q16 修复截图（4 / 255.39，633.30） |
| `screenshots/v6/` | 展示收敛截图 4 张：Q07 金额两位、Q12 编号+名称、Q17 件数整数、Q18 均值两位 |

每个 `roundX/` 内：

```text
QNN.sql         模型原始 SQL（未改写）
QNN.meta.json   题面、状态、tables/conditions/assumptions、usage、raw 响应
roundX.json     模型、参数、prompt/context 哈希
checks.json     逐题执行与断言结果（含展示检查）
```

## 3. 各轮结果

| 轮次 | 模板 | 三次通过 | 关键点 |
| --- | --- | --- | --- |
| round1 | v1 | 19、18、18 | Q18 三次全错（1.00） |
| round2 | v2 | 20、19、19 | Q18 修好；Q16 两次放大（2191.21） |
| round3 | v3 | 19、17、19 | 展示规则诱发结构回归（未采用） |
| round4 | v4 | 19、20、20 | Q16 修好；Q14 一次按时间判过期 |
| round5 | v5 | 20、20、20 | Q14/Q16/Q17 同时稳定 |
| round6 | v6 | 20、20、20 | 展示达标：426.00 / 整数 15 / 1.33 / 编号+名称 |

## 4. 复现

```powershell
.venv\Scripts\python.exe scripts\week14_nl2sql.py --prompt db\week-14\prompt-v6.md --round round6
```

重跑会覆盖同名目录；需要保留旧结果时换 `--round` 名称。

## 5. 交付对应

| 课程作业 | 对应材料 |
| --- | --- |
| 模式上下文文件 | `db/week-14/schema-context.json` + 校验脚本与测试 |
| 问题清单与提示模板 | `questions.json`、`prompt-v1..v6.md`、各版推导文档 |
| 调用及 SQL 文件 | `scripts/week14_nl2sql.py`、各轮 `QNN.sql` 与运行参数 |
| 分析与结果 | 各轮 `*-analysis.md`、`checks.json`、`reproducibility.md`、`screenshots/` |
