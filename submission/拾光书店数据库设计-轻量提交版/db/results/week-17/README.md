# 第 17 周验收记录与证据

[任务与口径](../../../docs/tasks/task-week-17.md) · [数据库对象与复现说明](../../week-17/README.md) · [阶段报告](../../../docs/reports/report-week-17.md) · [分工与签收](../../../docs/reports/team-division-v3.0.md)

## 1. 本机环境与验收库

- SQL Server 2025 Express `17.0.1000.7`，实例 `localhost\SQLEXPRESS`；ODBC Driver 18；`sqlcmd`；Python 3.14.3（`.venv`，pyodbc 5.3.0）。
- 原实例没有 `ShiguangBookstoreWeek15` 库。本次已在本机重建常驻实验库 `ShiguangBookstoreWeek15`（`scripts/week15_generate_sales.py` 固定种子生成 540 行 `week15.feature_dataset`，并部署 `db/week-16/schema.sql` 的 `week16` 表），在其上运行第 16 周 `train_predict.py` 得到新 `run_id=1` 成功批次（6 行，2026-12-16），`db/week-16/check_prediction.sql` 通过；复跑输出保存于 [week16-rerun](week16-rerun/)。
- 第 17 周验收另新建独立副本 `ShiguangBookstoreWeek7Week15Verify20261226f`（基线源库 `ShiguangBookstoreWeek6Runner2026120805082112a082`），部署经营侧入口对象、第 15 周固定种子 `week15` 数据（540 行）及 `week16` / `week17` 对象；验收完成后已删除，常驻 `ShiguangBookstoreWeek15`、源库与既有库未改动。
- `week15` 数据由 `scripts/week15_generate_sales.py` 按固定种子重建；样本数据均为合成数据。

## 2. 样例批次（验收副本内）

样例构建脚本把副本中商品 105 的 2026-12-15 `closing_stock` 由 39 调为 5 后按第 16 周同口径重算，生成新的 `run_id=1`（`SUCCESS`，`prediction_date=2026-12-16`；原第 16 周存档不变）。负例批次：更早合法批次 `run_id=2`、预测日 `2026-12-18` 批次 `run_id=3`、仅 5 行结果的缺行批次 `run_id=4`、FAILED 批次 `run_id=5`。

| goods_id | 名称 | 类别 | current_stock | forecast_units | safety_stock | suggested_units |
| --- | --- | --- | --- | --- | --- | --- |
| 101 | 经典文学 | 图书 | 49 | 10 | 11 | 0 |
| 102 | 计算机基础 | 图书 | 26 | 9 | 10 | 0 |
| 103 | 儿童绘本 | 图书 | 45 | 9 | 13 | 0 |
| 104 | 考试教辅 | 图书 | 183 | 9 | 8 | 0 |
| 105 | 文创笔记本 | 文创 | 5 | 6 | 8 | 9 |
| 106 | 文学书签 | 文创 | 31 | 4 | 5 | 0 |

证据：[样例清单](sample/sample.json) · [输入快照](sample/input.csv) · [输入摘要与哈希](sample/input.json) · [预测结果](sample/prediction_result.csv) · [批次记录](sample/prediction_run.csv)。样例输入 SHA-256：`cf2a4cb02e2e9c92f5a99706287cb8a03ce8597efcb5ca3e4e1e7357f7f28a41`。

商品主数据 101—106 已按样例批次 `current_stock` 写入副本 `dbo.goods`（图书/文创扩展行同时补齐），`stock_total` 与 `current_stock` 一致。构建与部署日志见 [logs/](logs/)。

## 3. 测试与独立核对

- **单元与集成测试**：`tests/test_week17_restock.py` 共 7 项全部通过（1 项纯计算 + 6 项真实数据库集成）：[tests.txt](tests.txt)。覆盖选批排除负例、整批入库与无需补货、实际量/差异原因与非法参数拒绝、实际量 0 的成功反馈、防重、临时触发器注入中途失败后的整批回滚与独立失败反馈、商品缺失回滚。
- **标准验收调用**：`scripts/week17_prepare_verify_db.py accept` 以受限库管用户执行一次整批补货（105：库存 5→14、流水 +9；其余 5 个商品写“无需补货”），输出见 [acceptance.txt](acceptance.txt)。
- **独立核对 SQL**：`db/week-17/check_restock.sql` 9 项断言全部通过，输出 `check_restock.sql PASS`：[sql-check.txt](sql-check.txt)。核对内容包括独立复算选批与函数一致、反馈与预测建议量一致、库存 = 预测 `current_stock` + 预测购入流水之和、流水来源列合法、成功反馈与流水一一对应及无孤立流水。

反馈结果（验收批次）：

| goods_id | suggested_units | actual_units | stock_before | stock_after | status |
| --- | --- | --- | --- | --- | --- |
| 101 | 0 | 0 | 49 | 49 | 无需补货 |
| 102 | 0 | 0 | 26 | 26 | 无需补货 |
| 103 | 0 | 0 | 45 | 45 | 无需补货 |
| 104 | 0 | 0 | 183 | 183 | 无需补货 |
| 105 | 9 | 9 | 5 | 14 | 成功 |
| 106 | 0 | 0 | 31 | 31 | 无需补货 |

## 4. 回归、展示材料与当前边界

- 本组未为第 17 周制作 UI，不进行录屏或截图；展示材料以命令行/终端返回结果充当证据，包括 [tests.txt](tests.txt)、[acceptance.txt](acceptance.txt)、[sql-check.txt](sql-check.txt) 及其他文本/CSV 输出。

- `tests.test_week15_dataset` 6 项全部通过：已在重建的常驻 `ShiguangBookstoreWeek15` 库上设置 `WEEK15_DSN` 运行，含数据库清单核对用例；输出见 [regression-week15.txt](regression-week15.txt)。
- `tests.test_week16_prediction` 8 项测试通过：[regression-week16.txt](regression-week16.txt)。首次运行时 `.venv` 缺少 `scikit-learn` 无法导入；后续使用离线 wheel 补装 `scikit-learn==1.10.0`（含 `scipy==1.18.1`、`numpy==2.5.5`、`joblib==1.6.0`、`threadpoolctl==3.6.0` 等）后重跑通过。第 17 周样例脚本仍以纯 Python OLS 按同口径重算，预测结果与第 16 周归档原始值在浮点精度内一致；未改动第 16 周脚本与批次。
- `ShiguangBookstoreWeek15` 已按固定种子重建为常驻实验库并部署 `week16` 表，重跑 `scripts/train_predict.py` 生成 `run_id=1` 成功批次；本次复跑文件保存在 [week16-rerun](week16-rerun/)，原第 16 周归档证据未改。
- `prepare-entry-copy.sql` 在实例默认备份目录留下的 `<验收库>.bak` 受权限保护，未能用普通用户删除；当前数据库列表中只有常驻 `ShiguangBookstoreWeek15`（及其他既有库），已无本次临时验收库。
- 未执行组员手工 SSMS 重放、跨机复验与个人签收；未自动提交 Git。
