# 第 17 周任务说明

来源：[第十七周任务讲解](../../homework/第十七周任务讲解.md)及同名 DOCX。转写与原件不一致时以 DOCX 为准。

经营场景：拾光书店（单门店 + 线上预订到店自提）。

本周主题：**预测驱动的补货闭环**。

> **状态：已完成。** §2 任务拆解与 §3 验收标准已按实现更新；验收记录见[第 17 周结果](../../db/results/week-17/README.md)，复现说明见[第 17 周数据库对象与脚本](../../db/week-17/README.md)。

## 1. 任务原文

> **第四阶段 · 第14—17周：数据库数据调用与分析**
>
> **阶段目标**　完成自然语言转 SQL 流程和销量预测驱动补货流程，理解数据库与外部程序之间的数据交换。
>
> **周次安排**
>
> | 周次 | 任务主题 / 理论联系 | 项目任务 | 当周产出 | 展示重点 |
> | --- | --- | --- | --- | --- |
> | 14 | 自然语言转换为 SQL | 调用 LLM 将 12—15 个自然语言问题转换为 SQL；人工归纳生成问题，调整提示模板后重新生成并执行。 | 模式上下文、初版与优化版提示模板、调用脚本、各轮 SQL 及分析记录。 | 展示首轮 SQL、问题归纳、提示调整和新一轮执行结果。 |
> | 15 | 销量数据集构造 | 从订单、订单明细、商品和库存生成近 90 天商品每日销量数据集，补齐无销售日期并划分训练/测试数据。 | 历史数据、feature_dataset.sql、训练集、测试集和质量检查结果。 | 一商品一天一行；无销售日补 0；划分顺序和统计口径正确。 |
> | 16 | 简单线性回归预测 | 调用 LinearRegression等 脚本按商品预测次日销量，将运行信息、预测结果和建议补货量写回数据库。 | train_predict.py、prediction_run、prediction_result、补货建议。 | 输入来自数据库，输出写回数据库，运行和数据版本可以追溯。 |
> | 17 | 预测驱动的补货闭环 | 用最新有效预测替换第三阶段的人工模拟值，更新补货事务。总结本学期的实验项目 | 更新后的补货事务、补货反馈记录、完整项目和阶段报告。 | 预测、建议、实际补货、库存变化和事务状态可以关联追溯。 |
>
> **第十七周任务  预测驱动的补货闭环**
>
> **1. 本周目标**
>
> 用最新有效预测替换第三阶段的人工模拟值，更新补货事务；回放自然语言转SQL流程和销量预测驱动补货流程，完成第四阶段项目与报告。
>
> **2. 任务**
>
> 1. 确定有效预测结果：从数据库中选择运行成功、预测日期符合本次补货要求的最新预测记录。明确“最新有效”的判断条件，不使用运行失败、预测日期过期或数据不完整的结果。
> 2. 更新补货事务：修改原有补货事务，使其从预测结果表读取商品预测销量和建议补货量，不再使用人工填写的模拟值。保留预测运行编号，便于追溯本次补货依据。
> 3. 完成补货入库：在数据库中执行补货事务，检查商品是否存在、补货数量是否有效，并按业务规则写入补货记录、更新库存。事务成功后提交；发生错误时回滚，避免只写入补货记录但库存未更新，或只更新库存但没有补货记录。
> 4. 记录补货反馈：将预测运行、商品、建议量、实际量、库存变化、执行状态与时间关联；说明差异原因。失败回滚后如需持久化失败反馈，应在回滚后的独立操作记录，不能依赖事务内随之回滚的记录。
> 5. 总结本学期项目：回顾数据库设计与ER建模、规范化与迁移、Web应用、数据库程序对象、事务与并发、预测数据集和预测驱动补货等工作，说明各部分如何衔接，并总结遇到的问题和解决方法。
>    - README：环境、依赖、输入输出、目录、脚本顺序和两类流程复现步骤；保存阶段报告、组内分工、展示材料与ai_log，未使用AI辅助则注明。

**范围说明**：同一 DOCX 在「阶段作业：数据库数据调用与补货应用（v3.0）」之后列出的阶段汇总要求（代码目录、自然语言查询结果目录、预测销量代码、阶段报告、组内分工、ai_log、小组提交与个人课程总结）属于阶段四整体要求，不属于本周任务，未纳入本节；DOCX 全文见 [Markdown 转写](../../homework/第十七周任务讲解.md)。

## 2. 本组任务拆解与说明

### 2.1 验收副本与主数据对齐

本机 SQL Server（实例 `localhost\SQLEXPRESS`）原先没有 `ShiguangBookstoreWeek15`，现已按固定种子重建为常驻实验库（`week15` 数据与 `week16` 表）。第 17 周验收不重建、不改动既有经营库，而是另建一份独立验收库副本，库名同时满足经营脚本的 `ShiguangBookstoreWeek7%` 前缀要求与第 15 周脚本的 `Week15` 子串要求（如 `ShiguangBookstoreWeek7Week15Verify`），在副本中完成：

- 部署经营侧 `dbo` / `api` / `auth` 结构、过程与基础数据（以现有经营库为结构底本，源库只读参考）；
- 用固定种子（`15152026`）重建第 15 周 `week15` 数据与 `week15.feature_dataset`（540 行，`dataset_id='week15-sales-v1'`），在副本建立 `week16.prediction_calendar` / `prediction_run` / `prediction_result`；
- 把预测商品 101—106 写入副本 `dbo.goods`，并补齐 `CK_goods_category` 要求的图书/文创扩展行：

| goods_id | 名称 | 类别 | 售价 | 初值 `stock_total` |
| --- | --- | --- | --- | --- |
| 101 | 经典文学 | 图书 | 49.80 | 49 |
| 102 | 计算机基础 | 图书 | 68.00 | 26 |
| 103 | 儿童绘本 | 图书 | 36.00 | 45 |
| 104 | 考试教辅 | 图书 | 42.00 | 183 |
| 105 | 文创笔记本 | 文创 | 29.80 | 5（原第 4 批调库存前为 39，样例批次按调后 5 计算） |
| 106 | 文学书签 | 文创 | 19.80 | 31 |

4 个图书在 `dbo.book` 补合成 ISBN 行，2 个文创在 `dbo.toy` 补内部编码行；名称、类别、售价取自 `week15.goods`，`stock_total` 取预测结果 `current_stock`，`reserved_qty=0`，`created_by` 取副本库管账号。验收完成后删除本次创建的临时/中间库（含验收副本），源库不动，只保留脚本与验收证据文件。

新增文件：`db/week-17/setup.sql`（流水扩展、反馈表、选批函数）、`db/week-17/procedure.sql`（`api.usp_restock_from_prediction` 与扩展后的 `api.usp_adjust_stock`）、`db/week-17/check_restock.sql`（只读独立核对）、`scripts/week17_prepare_verify_db.py`（副本 prepare/accept/cleanup）、`scripts/week17_build_sample.py`（正例批次与负例样本构建）、`tests/test_week17_restock.py`。

### 2.2 确定最新有效预测批次

`week17.fn_latest_valid_run(@prediction_date date)` 为内联表值函数，条件固定为：

- `prediction_run.status='SUCCESS'` 且 `finished_at IS NOT NULL`；
- `prediction_date = @prediction_date`；
- 该 `run_id` 的 `week16.prediction_result` 覆盖 `week15.goods` 全部商品（6 个，不重不漏；`FAILED`、`RUNNING`、缺行或出现未知商品均不选）；
- 按 `finished_at DESC, run_id DESC` 取第一条，无匹配返回空集。

调用方必须显式传入 `@prediction_date`，不接受直接指定 `run_id`；无有效批次时过程 `THROW`（53401）。验收时用不依赖该函数的独立 SQL 复算选批结果并比对。负例可参考第 16 周归档批次（批次 4 为 SUCCESS、批次 2 为 FAILED）或验收副本中构造的 FAILED、预测日不符、缺行批次。

### 2.3 扩展库存流水与调整过程

- `dbo.stock_movement` 增加 `prediction_run_id bigint NULL`（外键指向 `week16.prediction_run(run_id)`）；重写 `CK_stock_movement_source`：「购入」要求 `stock_after > stock_before`，`request_id` 与 `prediction_run_id` 恰有一个非空，`sale_id`、`return_item_id` 为空；「卖出 / 退货 / 损坏」分支增加 `prediction_run_id IS NULL`。原 `bounds`、`delta`、`changed_by` 检查及 `tr_stock_movement_guard` 保持有效。
- `api.usp_adjust_stock` 增加可选参数 `@prediction_run_id bigint = NULL`：仅「购入」可传且与 `@source_id` 互斥，其他类型必须为空；按来源写入 `request_id` / `prediction_run_id`。预测补货只通过本过程改库存与写流水，不直接写 `goods` / `stock_movement`。

### 2.4 新增补货事务 `api.usp_restock_from_prediction`

一次调用处理所选有效批次的全部商品。参数：

| 参数 | 说明 |
| --- | --- |
| `@employee_phone varchar(11)`、`@session_version int` | 库管身份与会话版本，经 `api.usp_require_employee` 校验 |
| `@prediction_date date` | 补货基准日；经 `fn_latest_valid_run` 选批，无有效批次 `THROW 53401` |
| `@adjustments nvarchar(max)=NULL` | 可选 JSON 数组 `[{"goods_id":105,"actual_units":8,"reason":"…"}]`；未列出商品按建议量补货 |

校验与执行：

1. JSON 逐项校验：`goods_id` 必须属于本批次且不得重复；`actual_units` 可省略，出现时须为非负整数（负数、小数、字符串拒绝）；与 `suggested_units` 不同时必须给非空 `reason`；建议量为 0 的商品提供正的 `actual_units` 拒绝。
2. 事务内按 `goods_id` 顺序逐行处理（`XACT_ABORT ON`）：
   - 防重：若 `(run_id, goods_id)` 已有 `status IN (N'成功', N'无需补货')` 的反馈，`THROW` 拒绝、不改库存，并在回滚后记失败反馈；此前只失败过的批次允许重试。
   - `suggested_units = 0`：不改 `goods`、不写流水，写反馈 `status=N'无需补货'`、`actual_units=0`。
   - `suggested_units > 0`：`actual = COALESCE(该项 actual_units, suggested_units)`；校验商品存在于 `dbo.goods`；`actual > 0` 时调 `api.usp_adjust_stock(@goods_id, @actual, N'购入', …, @prediction_run_id=@run_id)` 更新库存并写购入流水，`actual = 0` 时无库存变化；写反馈 `status=N'成功'`（含建议量、实际量、库存前后、差异原因）。
3. 全部商品成功后才提交；返回本次 `run_id` 与逐商品状态摘要。

失败处理（`TRY/CATCH`）：任一商品校验或写入失败即回滚整个事务，库存、流水、成功/无需补货反馈全部恢复；回滚后在独立事务插入一行 `status=N'失败'` 反馈（`run_id`、`goods_id`、建议量、尝试的实际量、`failure_reason`），再 `THROW` 重抛。选批失败、JSON 非法等商品处理前的错误无 `run_id` / `goods_id` 锚点，直接报错不写反馈。

### 2.5 反馈表 `week17.restock_feedback`

| 字段 | 取值 |
| --- | --- |
| `id` | 自增主键 |
| `run_id`, `goods_id` | 复合外键指向 `week16.prediction_result(run_id, goods_id)` |
| `suggested_units`, `actual_units` | 建议量；实际量（无需补货为 0） |
| `stock_before`, `stock_after` | 补货前后 `goods.stock_total` |
| `status` | `成功` / `无需补货` / `失败` |
| `reason` | 差异原因（实际量≠建议量时必填） |
| `failure_reason` | 失败原因（`失败` 行必填） |
| `handled_by`, `created_at` | 经办人（外键 `dbo.employee`）、记录时间（UTC） |

约束与索引：状态专属检查（成功行 `stock_after = stock_before + actual_units`；成功/无需补货行与库存、流水同事务；失败行 `failure_reason` 非空）；过滤唯一索引 `(run_id, goods_id) WHERE status IN (N'成功', N'无需补货')` 从数据库层防重。

### 2.6 正例样例构建与验收

- 在验收副本中构造新的预测批次（新 `run_id`）：把商品 105 的 2026-12-15 末日库存由 39 调为 5（仅动副本），重算次日预测得到 `suggested_units = 6 + 8 - 5 = 9 > 0`，其余 5 个商品建议量为 0，同一批次既有入库又有「无需补货」；源库与已有批次（含批次 4）不变。
- 负例样例：保留/构造 FAILED 批次、预测日不符批次、缺行批次，验证选批函数均排除。
- 验收 SQL 独立复算：选批结果、`stock_total` 前后差额、`stock_movement` 购入流水及 `prediction_run_id` 关联、反馈逐行内容、失败注入后整库快照（库存/流水/成功反馈无残留，失败反馈独立存在）、重复调用被防重拒绝。
- 测试：`tests/test_week17_restock.py` 覆盖选批、成功入库、无需补货、差异原因必填、非法参数、防重、注入失败回滚与失败反馈留存。
- 收尾：删除本次创建的临时/中间库（保留常驻 `ShiguangBookstoreWeek15`）；更新 `README.md` 的环境、脚本顺序与两类流程复现步骤；补齐阶段报告、组内分工、ai_log 与学期项目总结。本组未做第 17 周 UI，展示材料以命令行/终端返回结果作为证据，不另截图或演示；分工表签收人留空。

## 3. 验收标准

### 3.1 已定口径

| 口径 | 决定 |
| --- | --- |
| 补货基准日 | 显式参数（如 `@prediction_date`）；没有符合日期的有效批次时报错 |
| 处理粒度 | 一次调用处理所选有效批次的全部商品；逐商品调整通过可选 JSON 传入，未列出商品按建议量处理 |
| 建议量为 0 的商品 | 不产生库存变化，但逐行写一条反馈，状态标“无需补货” |
| 实际量 | 逐商品可选 `actual_units`，省略时等于建议量；与建议量不同时必须提供 `reason` |
| 防重 | 同一 `(run_id, goods_id)` 已有“成功”或“无需补货”反馈后，再次调用被拒绝并记失败反馈 |
| 主数据对齐 | 验收副本中把预测商品 101—106 写入 `dbo.goods`（补齐图书/文创扩展行），`stock_total` 初值取预测 `current_stock` |
| 正例样例 | 在验收副本中生成新的预测批次（新 `run_id`）再验收 Week17，不修改源库与已有批次 |
| 验收库 | 新建库副本，不动源库；验收结束后删除本次创建的临时/中间库 |

### 3.2 验收条目

| # | 课程要求 | 通过标准 |
| --- | --- | --- |
| 1 | 确定有效预测结果 | 显式传入补货基准日；只选 `status='SUCCESS'`、`prediction_date` 等于基准日、该批次商品结果齐全的记录，按完成时间与运行编号取最新；无匹配批次时明确报错。存在 FAILED、预测日不符或缺行批次时不得被选中；选批可由 SQL 独立复算 |
| 2 | 样例构建 | 在验收副本中构造新的预测批次（新 `run_id`，如调低某商品末日库存后按第 16 周同口径重算，得到 `suggested_units > 0`）；同一批中既有建议量大于 0 的商品，也保留建议量等于 0 的商品，用于分别验证入库与“无需补货”；验收时不得全部预测的建议补货量均为 0；并将预测商品 101—106 写入副本 `dbo.goods`（扩展行补齐，库存初值取 `current_stock`）；源库与旧批次保持不变 |
| 3 | 补货数量与差异 | 一次调用处理批次全部商品；建议量不接受人工填写，只从预测结果表读取 `suggested_units`；补货与反馈记录保存 `run_id` 及建议量，可按 `run_id` 回查预测行；逐商品实际量通过可选调整项给出，省略时等于建议量，与建议量不同时必须提供 `reason`，实际量为负或非整数应拒绝 |
| 4 | 补货入库与原子性 | 建议量为 0 的行不改库存并写“无需补货”反馈；大于 0 的行校验商品存在与数量合法后，`goods.stock_total` 增加实际量、产生对应库存流水并关联补货来源，库存、流水、补货与成功反馈在同一事务提交；同一 `(run_id, goods_id)` 已有成功或无需补货反馈时再次调用被拒绝并记失败反馈，库存不变 |
| 5 | 失败整体回滚 | 注入中途失败后，整批库存、库存流水、补货与成功反馈记录与操作前一致，无孤立记录、无开放事务；重复执行结论一致 |
| 6 | 反馈记录与追溯 | 每条反馈含运行编号、商品、建议量、实际量、差异原因、库存前后、执行状态（成功 / 失败 / 无需补货）、时间与经办人；可按运行编号联查预测结果与反馈 |
| 7 | 失败反馈独立留存 | 事务回滚后，在独立操作（回滚后的新事务）写入失败反馈与失败原因，不依赖被回滚的记录；该条失败记录可单独查到 |
| 8 | README 与项目材料 | README 含环境、依赖、输入输出、目录、脚本顺序，以及自然语言转 SQL、预测驱动补货两类流程的复现步骤；阶段报告、组内分工、展示材料、ai_log 齐全，未使用 AI 辅助则注明 |
| 9 | 学期项目总结 | 回顾数据库设计与 ER 建模、规范化与迁移、Web 应用、数据库程序对象、事务与并发、预测数据集与补货闭环；说明各部分如何衔接，并总结遇到的问题与解决方法 |
