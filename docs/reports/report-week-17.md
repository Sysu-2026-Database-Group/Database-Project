# 第 17 周阶段报告：预测驱动的补货闭环与学期项目总结

[第 17 周任务说明](../tasks/task-week-17.md) · [数据库对象与复现](../../db/week-17/README.md) · [验收记录与证据](../../db/results/week-17/README.md) · [AI 使用记录](../ai-usage-log.md)

## 1. 本周目标与范围

第 17 周以第 16 周的次日销量预测和建议补货量为输入，替换第三阶段人工填写的模拟数量，完成“最新有效预测 → 整批补货事务 → 库存/流水/反馈 → 差异原因与失败留痕”的闭环，并在此基础上总结本学期项目。实验在新建的独立验收副本内完成，不改源经营库与既有预测批次；验收结束后删除临时/中间库。

## 2. 实现内容

- **选批**：`week17.fn_latest_valid_run(@prediction_date)` 只取 `status='SUCCESS'`、`finished_at` 非空、预测日期相符、结果商品集合与 `week15.goods` 完全一致（不缺、不重、不多）的批次，按完成时间与运行编号倒序取第一条；无匹配时补货过程抛 `53401`。验收 SQL 用不依赖该函数的独立查询复算。
- **库存流水来源扩展**：`dbo.stock_movement` 增加 `prediction_run_id`（外键指向 `week16.prediction_run`），重写 `CK_stock_movement_source` 使“购入”在 `request_id` 与 `prediction_run_id` 间二选一；`api.usp_adjust_stock` 末尾追加可选参数 `@prediction_run_id`，既有调用方式不变。触发器和原有数量/来源检查保持有效。
- **整批补货事务** `api.usp_restock_from_prediction(@employee_phone, @session_version, @prediction_date, @adjustments)`：一次调用处理批次全部商品；`@adjustments` 为可选 JSON 数组，逐商品给出实际量与差异原因。缺少或非法参数在事务前拒绝；事务内按商品编号顺序处理：先检查 `(run_id, goods_id)` 防重（已存在成功/无需补货反馈则拒绝），建议量为 0 写“无需补货”反馈且不改库存，大于 0 时校验商品存在，调 `api.usp_adjust_stock` 写库存与带 `prediction_run_id` 的“购入”流水并写“成功”反馈；全部成功才提交。差异化实际量必须给原因，实际量必须为非负整数，建议量为 0 时不允许正实际量。
- **反馈表与失败留痕**：`week17.restock_feedback` 记录运行编号、商品、建议量、实际量、库存前后、状态（成功/无需补货/失败）、差异原因、失败原因、经办人与时间，并设状态专属检查与过滤唯一索引 `(run_id, goods_id)` 防重。过程使用 `XACT_ABORT ON` + `TRY/CATCH`：中途失败整批回滚后，在独立语句写入“失败”反馈和原因，再重抛错误；仅失败过的批次允许重试。
- **验收副本与样例**：本机原先没有 `ShiguangBookstoreWeek15` 库，随后按固定种子重建为常驻实验库并部署 `week16` 表、重跑第 16 周预测（`run_id=1`，`check_prediction.sql` 通过）；第 17 周验收另按既有 runner 基线复制方式新建 `ShiguangBookstoreWeek7Week15Verify*` 副本，在副本内用固定种子生成第 15 周 540 行特征数据，建 `week16`/`week17` 对象；把商品 105 末日库存由 39 调为 5 后重算次日预测，得到新批次：105 建议量 `6+8−5=9`，其余 5 个商品为 0；将 101—106 按名称/类别/售价写入 `dbo.book`/`dbo.toy`/`dbo.goods`（库存初值取 `current_stock`），并构造更早合法批次、预测日不符、缺行、FAILED 四类负例。补货事务直接作用于 `dbo.goods` 与 `dbo.stock_movement`，反馈可回溯预测批次与流水。

新增文件见 [db/week-17/README.md](../../db/week-17/README.md)：`db/week-17/setup.sql`、`procedure.sql`、`check_restock.sql`，`scripts/week17_prepare_verify_db.py`、`week17_build_sample.py`，`tests/test_week17_restock.py`。

## 3. 验收结果

- 测试 `tests/test_week17_restock.py` 7 项通过（纯计算 1 项 + 真实数据库集成 6 项），覆盖选批、整批入库、无需补货、差异原因与非法输入、防重、注入失败回滚与独立失败反馈、商品缺失回滚：见 [tests.txt](../../db/results/week-17/tests.txt)。
- 标准整批调用 `accept` 输出：商品 105 库存 5→14、购入流水 +9，其余 5 个商品各写一条“无需补货”反馈且库存不变：见 [acceptance.txt](../../db/results/week-17/acceptance.txt)。
- 独立核对 `db/week-17/check_restock.sql` 9 项断言全部通过（`check_restock.sql PASS`）：见 [sql-check.txt](../../db/results/week-17/sql-check.txt)。
- 临时验收副本已删除（数据库列表无 `ShiguangBookstoreWeek7Week15Verify*`），常驻 `ShiguangBookstoreWeek15` 已重建并保留；源经营库与既有预测批次未修改；备份目录中 `prepare-entry-copy.sql` 生成的 `.bak` 受实例权限保护未删除。
- 回归：`tests.test_week15_dataset` 6 项全部通过（在重建的常驻 `ShiguangBookstoreWeek15` 库上设置 `WEEK15_DSN` 运行）；`tests.test_week16_prediction` 8 项在离线补齐 `scikit-learn==1.10.0` 后全部通过；第 17 周 7 项与 `check_restock.sql` 9 项在重建的新验收副本上复跑通过。
- 展示材料与签收：本组未制作第 17 周 UI，不另做截图或演示；展示证据以命令行/终端返回结果（测试输出、`acceptance` 输出、`check_restock.sql` 输出等）为准。未完成组员手工 SSMS 重放、跨机复验；签收人留空。

## 4. 本学期项目总结

### 4.1 各阶段如何衔接

1. **ER 建模与关系设计（第 1—5 周）**：围绕“商品—库存—采购—销售—退货—预订—会员—资金”建立实体与联系，确定了商品扩展（图书/文创）、单据头行、库存计数、资金流水与会员卡等核心口径，Web 数据字典与 ER 图作为后续统一结构。
2. **规范化与迁移（第 6 周）**：以迁移脚本把早期表结构规范化到当前结构，保留迁移记录与原始基线；通过 `prepare-entry-copy.sql` 在独立副本上建立 Week7 运行库，使实验和测试不污染源库。
3. **Web 应用（第 7—9 周）与数据库程序对象（第 10 周）**：应用层保持轻薄，权限、计算和写入尽可能下沉为 `dbo` 约束、触发器、`api` 存储过程；角色只调用授权过程，直接写底表被拒绝。第 15—17 周继续复用同一入口基础与所有权链。
4. **事务与并发（第 11—13 周）**：库存统一经 `api.usp_adjust_stock` 更新 `goods` 与 `stock_movement`，销售、收货等业务在存储过程内以事务、幂等键和锁保护；第 17 周补货过程沿用同一库存入口，新增预测批次来源，把“预测—建议—实际—库存—反馈”放在同一事务边界内，同时用独立失败反馈解决回滚后的持久化问题。
5. **自然语言转 SQL（第 14 周）**：从实际数据库导出模式上下文 JSON，固定 20 道业务问题，迭代 6 版提示模板并做三轮可复现实验，形成“模式上下文—模板—调用脚本—结果/分析”的可重复流程与证据。
6. **销量数据集与线性回归预测（第 15—16 周）**：从合成业务单据生成 90 天商品每日特征表（缺失日补 0、按日期划分训练/测试），第 16 周从数据库读取特征训练线性回归，写回 `prediction_run`/`prediction_result` 与建议补货量，并记录成功、失败批次与证据。
7. **预测驱动的补货闭环（第 17 周）**：把第 16 周预测结果接入补货事务，以显式基准日选择最新有效批次，整批处理商品，记录补货反馈、差异原因与失败留痕，完成课程要求的“预测 → 建议 → 实际补货 → 库存变化 → 事务状态可关联追溯”。

### 4.2 遇到的问题与解决方法

- **第 14 周模板回归**：给提示增加展示精度规则后模型重写查询结构导致已正确题目回归；原因是缺少“改动范围”约束，最终改为只允许改 SELECT 列表并保留护栏规则后稳定通过。
- **第 15—16 周环境与版本**：第 16 周 `week16` 建表脚本将库名限定为 `ShiguangBookstoreWeek15`，第 17 周验收需在同一副本同时含经营侧 `dbo/api` 与预测侧 `week15/week16`，因此在 `setup.sql` 中复用相同表定义建 `week16`，不改原第 16 周脚本；商品 101—106 与经营库 1—12 不重合，采用在验收副本写入预测商品及其图书/文创扩展行并取 `current_stock` 作为库存初值。
- **SQL Server 批处理与约束细节**：`stock_movement` 新增列在同一批次中被新约束引用导致编译失败，拆分为列新增与约束两个批次；反馈表外键列与 `prediction_result.goods_id` 类型不一致（`bigint` vs `int`）改为一致；写入显式 `dbo.goods.id` 需 `SET IDENTITY_INSERT ... ON`。
- **验收副本与权限**：`prepare-entry-copy.sql` 通过实例默认备份/数据目录执行备份还原，普通用户无法删除备份目录文件，故采用新库名方式避免重名冲突；反馈表和 `week17` 模式拒绝应用角色直接读写，只授予 `api.usp_restock_from_prediction` 执行权限。
- **工具链环境**：本机 `.venv` 原先缺少 `scikit-learn` 且联网下载超时，原第 16 周测试无法导入；第 17 周样例先以纯 Python 最小二乘按同口径重算并复现原预测值，随后离线补齐下载的 cp314 wheel（`scipy==1.18.1` 与本地纯 Python `threadpoolctl==3.6.0` 等）安装 `scikit-learn==1.10.0`，重跑 `tests.test_week16_prediction` 8 项通过，未改动第 16 周代码与证据。

### 4.3 局限与后续

本周数据均为合成数据；第 17 周验收副本已删除，保留 SQL 脚本、样例输入快照与验收输出供复现。本组未做第 17 周 UI，展示材料以命令行返回结果作为证据，不另截图或演示；签收人留空；组员人工重放与跨机复验未做记录。
