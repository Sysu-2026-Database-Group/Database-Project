# 第 17 周 · 预测驱动的补货闭环

[任务与口径](../../docs/tasks/task-week-17.md) · [验收记录与证据](../results/week-17/README.md) · [阶段报告](../../docs/reports/report-week-17.md)

> 两类流程复现入口：自然语言转 SQL 见 [第 14 周 README](../week-14/README.md) §3；预测驱动补货见本文 §3—§5。

## 1. 文件

| 路径 | 作用 |
| --- | --- |
| `db/week-17/setup.sql` | 在验收副本建立（若缺失）`week16` 三张预测表与 2026-12-16 日历行；给 `dbo.stock_movement` 增加 `prediction_run_id` 及外键并重写来源检查；建立 `week17.restock_feedback`、状态约束、过滤唯一防重索引与 `week17.fn_latest_valid_run`；对应用角色拒绝直接读写 `week17` 模式 |
| `db/week-17/procedure.sql` | 扩展 `api.usp_adjust_stock`（末尾追加可选 `@prediction_run_id`）；新增整批补货过程 `api.usp_restock_from_prediction` 并授权给 `bookstore_app_inventory` |
| `db/week-17/check_restock.sql` | 只读独立验收 SQL：不复用选批函数复算最近有效批次，核对反馈、库存、预测购入流水与防重/一致性约束，全部通过打印 `check_restock.sql PASS` |
| `scripts/week17_prepare_verify_db.py` | 子命令 `prepare` 新建独立验收副本并部署对象/数据/样例；`accept` 重置并执行一次标准补货调用；`cleanup` 仅删除匹配前缀的验收副本 |
| `scripts/week17_build_sample.py` | 在验收副本调低商品 105 末日库存并重算次日预测，写入新预测批次、正例负例批次与 101—106 主数据；生成样例输入/输出归档 |
| `tests/test_week17_restock.py` | 纯计算用例 + 需 `WEEK17_TEST_ADMIN_DSN` 的真实数据库集成用例（选批、整批补货、差异原因、防重、注入失败回滚与独立失败反馈、商品缺失回滚） |
| `db/results/week-17/` | 本次验收的样例、日志、测试与 SQL 核验输出 |

## 2. 环境与依赖

- Windows + SQL Server（本次本机实例 `localhost\SQLEXPRESS`，SQL Server 2025 Express 17.0.1000.7）+ `sqlcmd` + ODBC Driver 18 或 17。
- 仓库 `.venv`：`requirements.txt`（Flask、pyodbc 5.3）。本周边界只依赖 `pyodbc` 与标准库；样例重算用纯 Python 最小二乘，不要求安装 scikit-learn。
- 第 17 周不改既有经营库、第 15/16 周脚本与既有批次；验收副本是独立一次性库。

## 3. 验收副本的建立与清理

库名必须同时满足经营脚本前缀 `ShiguangBookstoreWeek7` 与第 15 周脚本要求的 `Week15` 子串，例如：

```powershell
.venv\Scripts\python.exe -X utf8 scripts\week17_prepare_verify_db.py prepare `
  --server localhost\SQLEXPRESS --database ShiguangBookstoreWeek7Week15Verify20261226
```

`prepare` 的步骤（全部输出写入 `db/results/week-17/logs/`）：

1. 优先复用现有 `ShiguangBookstoreWeek6Runner*` 基线库；没有时按仓库基线脚本顺序临时建立 `ShiguangBookstoreWeek6RunnerW17*`（由 `cleanup --source-database` 清理）。
2. 用 `db/prepare-entry-copy.sql` 从基线复制独立副本，随后按 `scripts/project_runner.py` 的入口基础顺序部署经营侧 `dbo/api/auth` 过程（`entry-foundation.sql`、`function.sql`、`procedure.sql`、`sale-entry.sql`、`workspace-entry.sql`、`operations-entry.sql`、`shop-entry.sql`、`reservation-entry.sql`、`management-entry.sql`、`member-entry.sql`、`return-entry.sql` 及两项检查）。
3. 调用 `scripts/week15_generate_sales.py --reset` 在副本内生成固定种子 `15152026` 的 540 行 `week15.feature_dataset`。
4. 部署 `db/week-17/setup.sql`、`db/week-17/procedure.sql`。
5. 调用 `scripts/week17_build_sample.py`：把副本中商品 105 的 2026-12-15 `closing_stock` 由 39 调为 5，用第 16 周同口径特征（周末、节假日、昨日净销量、7 日均值）重算 6 个商品次日预测，写入新 `run_id` 的 `SUCCESS` 批次（105 建议量 9，其余 5 个为 0），并把 101—106 写入 `dbo.book`、`dbo.toy`、`dbo.goods`（`stock_total` 取该批次 `current_stock`）。同时写入 4 个负例批次：更早的合法成功批次、预测日不符批次、缺行成功批次、FAILED 批次。样例输入快照、哈希、预测结果和批次清单输出到 `db/results/week-17/sample/`。

清理（验收结束后删除本次验收库，源库与既有库不动）：

```powershell
.venv\Scripts\python.exe -X utf8 scripts\week17_prepare_verify_db.py cleanup `
  --database ShiguangBookstoreWeek7Week15Verify20261226
```

若 `prepare` 曾临时新建基线库，再加 `--source-database ShiguangBookstoreWeek6RunnerW17...`。`prepare-entry-copy.sql` 在实例默认备份目录保留一份 `<库名>.bak`（该目录普通用户无权限删除）；因此再次运行请换一个新的验收库名。

## 4. 补货过程与选批口径

- 选批函数：`week17.fn_latest_valid_run(@prediction_date)` 只取 `status='SUCCESS'`、`finished_at` 非空、`prediction_date=@prediction_date`，且结果商品集合恰为 `week15.goods` 全部 6 个商品（不重、不缺、不多），按 `finished_at DESC, run_id DESC` 取第一条；无有效批次时过程抛 `53401`。
- 调用（库管身份；一次处理该批次全部商品）：

```sql
EXEC api.usp_restock_from_prediction
    @employee_phone = '13800000002',
    @session_version = 1,
    @prediction_date = '2026-12-16',
    @adjustments = N'[
        {"goods_id":105,"actual_units":8,"reason":"到货复核调整"}
    ]';
```

`@adjustments` 可省略，未列出的商品按预测建议量处理。实际量默认等于建议量；与建议量不同必须给非空 `reason`；`actual_units` 必须为非负整数；建议量为 0 的商品给正实际量会被拒绝。建议量为 0 写“无需补货”反馈且不改库存；建议量大于 0 校验商品存在后按实际量调 `api.usp_adjust_stock` 写库存与带 `prediction_run_id` 的“购入”流水，并写“成功”反馈。已存在“成功”或“无需补货”反馈的 `(run_id, goods_id)` 再次调用会被 `53404` 拒绝（只失败过的批次允许重试）。
- 失败处理：`XACT_ABORT ON` 下中途失败回滚整批库存、流水与成功/无需补货反馈；回滚后在独立语句写入“失败”反馈（含失败原因与尝试实际量），再重新抛出错误。

## 5. 验收步骤

```powershell
$env:WEEK17_TEST_ADMIN_DSN = 'DRIVER={ODBC Driver 18 for SQL Server};SERVER=localhost\SQLEXPRESS;DATABASE=ShiguangBookstoreWeek7Week15Verify20261226;Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=no;'
.venv\Scripts\python.exe -X utf8 -m unittest tests.test_week17_restock -v

.venv\Scripts\python.exe -X utf8 scripts\week17_prepare_verify_db.py accept `
  --database ShiguangBookstoreWeek7Week15Verify20261226

sqlcmd -S "localhost\SQLEXPRESS" -E -C -b -f 65001 `
  -d ShiguangBookstoreWeek7Week15Verify20261226 `
  -v DatabaseName=ShiguangBookstoreWeek7Week15Verify20261226 `
  -i db\week-17\check_restock.sql -W -s "|"
```

测试覆盖：选批排除 FAILED / 预测日不符 / 缺行 / 更早合法批次；正常整批入库与“无需补货”；实际量省略/差异与原因必填、非法数量拒绝；零建议量正实际量拒绝；重复调用防重；临时触发器注入中途失败后的整批回滚与独立失败反馈；商品缺失业务失败回滚。`check_restock.sql` 独立复算选批并核对反馈、库存与流水一致。

注意：样例脚本保留第 16 周同口径特征与纯 Python OLS，不依赖 `scikit-learn`（原始预测值与原归档批次一致，见[验收记录](../results/week-17/README.md)）。本机 `.venv` 原先缺少该包，已离线补装 `scikit-learn==1.10.0`（`scipy==1.18.1`、`numpy==2.5.5`、`joblib==1.6.0`、`threadpoolctl==3.6.0` 等），`tests.test_week16_prediction` 8 项测试已通过；在本机可沿用该环境运行 `scripts/train_predict.py`。
