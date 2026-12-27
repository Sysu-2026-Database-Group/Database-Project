# 第三阶段实验报告（v2.0）

- 覆盖范围：第 10—13 周（数据库编程与事务处理）
- 状态：技术验收完成，组内签收待填
- 相关材料：[第 10 周任务](../tasks/task-week-10.md) · [第 11 周任务](../tasks/task-week-11.md) · [第 12 周任务](../tasks/task-week-12.md) · [第 13 周任务](../tasks/task-week-13.md) · [组内分工](team-division-v2.0.md) · [AI 使用记录](../ai-usage-log.md)
- 本周次报告：[第 11 周](report-week-11.md) · [第 12 周](report-week-12.md) · [第 13 周验收](../../db/results/week-13/README.md)

第 0 节为复现说明，对应课程对阶段交付 README 的要求；第 1—3 节为设计思路、实验过程与总结。

## 0. 复现说明

### 0.1 数据库对象的职责

阶段新增对象集中在五份脚本，另有演示和实验脚本不参与建库。

| 脚本 | 主要对象 | 职责 | 入口与调用方 | 主要异常 |
|---|---|---|---|---|
| `db/function.sql` | `dbo.fn_sales_by_goods`、`dbo.fn_replenishment_quantity`、`dbo.fn_member_discount_rate`、`dbo.fn_sale_discount`；`report.fn_product_sales_rank`、`report.fn_cumulative_sales_by_date`、`report.fn_cumulative_sales_by_product`、`report.fn_moving_average_sales`、`report.fn_sales_net_lines` | 按商品汇总销量与实收、计算建议补货量、解析会员折扣率并计算折后金额、生成排名/累计/移动平均的净口径结果 | 前四个由过程调用；`report` 下五个为表值函数，可直接 SELECT，页面经过程取数 | 空值、反序日期或未知会员返回空集或 `NULL`，由调用过程转成错误码 |
| `db/procedure.sql` | `api.usp_sales_statistics`、`api.usp_replenishment`、`api.usp_adjust_stock` | 店长销售统计、库管补货建议、库存调整与库存流水的唯一写入口 | 页面经 DAO 调用；`usp_adjust_stock` 只允许既有过程在活动事务中执行 | `53001` 日期非法、`52301` 参数非法、`52302` 库存不足、`52304` 商品不存在 |
| `db/trigger.sql` | `dbo.tr_stock_movement_guard` | 库存流水插入的重复校验：行内边界、`quantity` 与前后数量之差、每商品本次最后一条与 `goods.stock_total` 一致、多行集合处理 | `stock_movement` 插入时触发 | `52401` 行内不合法、`52403` 与当前库存不一致、`547` 约束失败 |
| `db/sale-entry.sql` | `api.usp_sale_quote`、`api.usp_sale_create`、`api.usp_sale_calculate`、`api.usp_sale_commit`、`api.usp_sale_catalog`、`api.usp_sale_get`、`api.usp_sale_result` | 销售报价、成交事务、本人凭证查询 | 收银员；销售人员由会话与岗位校验 | `52101` 明细分非法、`52103` 商品不可售、`52104` 可售量不足、`52105` 积分超限、`52106` 同键异内容、`52107` 报价过期 |
| `db/operations-entry.sql` | `api.usp_operation_write`（`receive` 分支）、`api.usp_operation_quote`、`api.usp_operation_read`、`api.usp_operation_actor` | 采购收货入库，写收货状态、时间、操作人与入库流水 | 库管；采购单须已审批且已付款 | 岗位或状态不符时拒绝，整笔回滚 |
| `db/recursive_query.sql` | 临时分类树与递归 CTE | 演示根相对层级与 ID 路径 | 演示脚本，直接执行 | 不存在编号返回 0 个后代 |
| `db/window_query.sql` | 三条查询 | 演示排名、累计、移动平均的实际输出 | 只读演示脚本 | 无销售窗口返回 0 行值 |
| `db/order_transaction.sql`、`db/restock_transaction.sql` | 事务演示 | 调用既有销售与收货入口，验证提交与同键重放 | 隔离副本，受限业务账号 | 重放不产生第二张单 |
| `db/week-13/*.sql` | A/B 实验脚本、`setup.sql`、`reset.sql`、`cleanup.sql`、`session.sql`、`observe.sql` | 锁等待、脏读、不可重复读、死锁与改进四组实验 | 两个会话手工执行，或运行器自动重放 | 死锁返回 `1205` |

调用关系上，写入路径是封闭的：页面 → DAO → `api` 过程 → `dbo` 函数与表；应用角色对 `dbo` 表没有直接 DML 权限，库存只能经 `usp_adjust_stock`，成交只能经 `usp_sale_create`（或取货的 `usp_pickup_create`）。异常处理统一为过程抛错误码、整笔事务回滚，不用部分写入表达失败。

### 0.2 脚本执行顺序

统一入口为根目录 `run.ps1`，`setup` 从仓库脚本建立基线，`test` 在其上建独立副本。

基线（新建一次性库，顺序由 `scripts/project_runner.py` 固定）：

```text
schema.sql → sample-data.sql → checks/verify.sql → constraint-ddl.sql → view.sql
→ migration.sql → checks/migration-check.sql → application-baseline.sql
→ checks/application-baseline-check.sql → tests/application-baseline.sql
→ sample-data-week-6.sql → migration-stock-before-after.sql → trigger.sql
→ regression.sql → 对象检查（触发器、视图、筛选唯一索引）
```

副本（每个测试副本各执行一次）：

```text
prepare-entry-copy.sql（从基线复制）→ entry-foundation.sql
→ function.sql → procedure.sql → sale-entry.sql → workspace-entry.sql
→ operations-entry.sql → shop-entry.sql → reservation-entry.sql
→ management-entry.sql → member-entry.sql → return-entry.sql
→ checks/application-baseline-check.sql → checks/application-permissions-check.sql
```

副本建成后依次执行第 10 周对象用例、第 11 周三组窗口用例与触发器用例、`recursive_query.sql`、第 13 周双会话重放，最后在销售副本上跑真实销售与收货回归。

两点需要说明：`window_query.sql`、`order_transaction.sql`、`restock_transaction.sql` 是只读演示或事务演示脚本，**不参与建库**，对象由 `function.sql`、`sale-entry.sql`、`operations-entry.sql` 提供；`recursive_query.sql` 只在副本上执行，不进入基线。

### 0.3 测试数据准备

- 基线样例：`schema.sql` 建 19 张表、47 个外键，`sample-data.sql` 装载 77 行，截面时点为 2026-09-20 收盘，现金 1430.30、经营盈亏 −69.70。
- 扩充样例：`migration.sql` 迁移到第六周结构，`sample-data-week-6.sql` 装载 W6-S01—W6-S11，得到 20 张用户表、49 个外键，现金 555.30、经营盈亏 −944.70。
- 第 13 周实验数据：`db/week-13/setup.sql` 建简化库存表与单据表，P 库存 10、Q 库存 8；每轮开始前用 `reset.sql` 复位，`cleanup.sql` 删除实验表。
- 副本数据：运行器每次用新库名建 auth 与 sale 两个副本，测试结束校验业务表指纹、清理临时登录，不触碰经营库。

### 0.4 两个业务事务的完整流程

**订单完成（门店销售）**：收银员选商品 → `usp_sale_quote` 出报价（价格、会员折扣、积分抵扣上限、可售量）→ 顾客确认 → `usp_sale_create` 带请求键提交。同一事务写入销售单与明细、库存与流水、资金流水、积分流水和请求记录；任一步失败整笔回滚，请求键同内容重放返回原回执、异内容报 `52106`。项目没有「已完成」状态，**事务提交即订单完成**，因此不存在「再次完成同一张单」的入口。

**模拟补货入库**：库管建采购申请 → 店长审批 → 店长付款 → 库管收货。收货走 `usp_operation_write` 的 `receive` 分支，同一事务写入 `purchase_request` 的收货状态、收货时间、收货人与 `stock_movement` 入库流水；采购单未审批、未付款或已收货时拒绝。收货同键重放只返回原结果，不重复入库。

两项事务的库存写入都收敛到 `usp_adjust_stock`，取商品锁与更新均按 `goods_id` 排序。

### 0.5 双会话并发实验的操作步骤

完整步骤见 [第 13 周实验重放](../../db/week-13/README.md)，要点：

1. 建专用实验库，A、B 两个窗口连接同一库，各执行 `session.sql`，确认 `@@SPID` 不同并记录隔离级别、RCSI 状态与版本；在 A 执行一次 `setup.sql`。
2. 每轮开始前确认 A、B 的 `@@TRANCOUNT` 均为 0，执行 `reset.sql` 复位 P=10、Q=8。
3. 按脚本内 `-- STEP` 标签分段执行，一次只选中当前步骤到下一标签之间的语句；需要等待时切到另一窗口继续，必要时用第三个窗口执行 `observe.sql` 查锁。
4. 四组实验的执行顺序：`A1 → B1 等待 → A2_COMMIT`（P=13）或 `A2_ROLLBACK`（P=15）；`A1 → B1_DIRTY 读到 15 → A2`；`A1_COMMITTED 读到 10 → B1 → A2 读到 15`，重置后 `A1_REPEATABLE → B1 等待 → A2 再读 10`；`A1 → B1_REVERSE → A2 等待 → B2_REVERSE` 捕获 `1205`，重置后按商品编号统一顺序重跑。
5. 实验结束两会话各执行 `session-cleanup.sql`，确认开放事务为 0，再由空闲窗口执行 `cleanup.sql` 删除实验表。锁等待超时为 15 秒，人工取证时可延长。

自动路径：`run.ps1 test` 在 auth 副本上重放双会话实验，日志写入 `.runner/test-*/**-week13-dual-session.log`；RCSI 开启轮按 README 的独立命令新建空库重放。

## 1. 设计思路

**规则下沉，应用做薄。** 库存、折扣、积分、资金的一致性都在数据库内解决：写入只经过程，跨表校验由过程与约束承担，触发器只做重复校验。应用层只负责身份、参数绑定和页面，不重复实现业务规则，避免两处规则漂移。

**口径统一为净额。** 排名、累计、移动平均都按扣除退货后的净销量与净收入计算，净额明细由同族的 `report.fn_sales_net_lines` 提供，三个报表对同一区间给出同一个总额（区间总额 15 件 / 633.30 元）。

**事务以提交为完成。** 销售状态只有已付、部分退款、已全退，没有中间态，因此不引入「完成」状态或完成事件表；订单完成的判定就是事务提交，重复保护交给请求键与唯一索引，而不是额外的状态机。

**并发按编号排序。** 两条业务都可能同时更新多个商品，统一按 `goods_id` 顺序逐项加锁，消除交叉持有；死锁不作为常态处理，只保留 `1205` 后的整笔重试位置。

## 2. 实验过程

### 2.1 数据库程序对象

第 10 周完成四个对象并接入页面：表值函数 `fn_sales_by_goods` 按商品汇总销量与实收；标量函数 `fn_replenishment_quantity` 按「目标可售量 − 当前可售量」给建议量，目标量由库管每次查询传入，不新增字段；`usp_sales_statistics` 返回整店统计的 `result_json`，订单按单头计数避免多明细重复；`usp_adjust_stock` 作为唯一库存写入口，同事务更新 `goods` 与写入带前后数量的 `stock_movement`。折扣链拆成 `fn_member_discount_rate`（取卡档倍率）与 `fn_sale_discount`（先打折、后扣积分）。

第 11 周补一个触发器：库存审计用 `AFTER INSERT` 的 `tr_stock_movement_guard` 做四项重复校验，用 `inserted` 集合加 `ROW_NUMBER()` 处理多行，不假设单行。**订单完成规则不采用触发器**：课程原文要求触发器，但项目没有「已完成」状态，也没有完成事件可作挂点，经与助教确认改为过程校验——明细、商品、可售量、积分上限、报价时效都在 `usp_sale_calculate` / `usp_sale_commit` 内检查，重复由请求键、预订行 `UPDLOCK,HOLDLOCK` 与 `UX_sale_reservation_id` 拦截。

异常处理按层分工：过程抛业务错误码并整笔回滚；约束与触发器兜底返回 `547`、`52401`、`52403`；函数不抛错，非法输入返回 `NULL` 或空集，由调用方决定语义。这样同一个失败在函数层是「算不出来」，在过程层才是「业务不允许」。

### 2.2 高级查询

**窗口查询**解决三类报表问题，都基于净口径：

| 查询 | 业务问题 | 关键逻辑 | 验证 |
|---|---|---|---|
| 排名 | 本期哪些商品卖得最好 | `RANK()` 按净销量/净收入/净订单数三指标排名，并列保留并跳号；各指标带业务解释与展示顺序 | 净收入第 1 为 SQL Server 实战（净销量 4、255.39）；净销量第 2 名并列（百年孤独、拾光钥匙扣） |
| 累计 | 销售额如何逐日累积 | 两种模式：按日期、按商品；累计值单调不减，最后一行等于区间总额 | 净销量 15、净收入 633.30，末行与总额一致 |
| 移动平均 | 近期销售趋势 | 指定日期及其前 2 个日历日，缺销售日补 0，3 日窗口求均值 | 2026-09-27 为 1.33 件 / 50.13 元；空窗口显示 0 并提示无数据 |

访问按岗位控制：游客只取净销量，非店长的收入/订单数请求回退为净销量，累计与移动平均对非店长返回 403。

**递归查询**用于层级问题：临时分类树 + 递归 CTE，输出根相对层级与 ID 路径，路径含祖先编号以防重复访问，递归深度限制 100。商品类型目前只有「图书/文创」两个平面类型，不是层级分类，因此递归树只存在于临时表，不并入生产模型——这一点是设计取舍，不是数据缺失。

### 2.3 业务事务

第 12 周把两项事务做成可复跑的脚本：`order_transaction.sql` 调报价与成交入口，`restock_transaction.sql` 经授权读取过程定位已审批已付款的采购单再调收货。两项都验证了三件事：正常提交后库存、流水、单据、资金、积分同时到位；同请求重放不产生第二张单或第二条入库流水；中途故障整笔回滚。收货还新增了 `received_by`、`received_at` 两列，旧记录从购入库存流水回填，缺来源流水的单据显式阻止迁移，不用推测值。

第 13 周在此基础上做真实回归：两张单都以 Q、P 顺序传入明细，库存流水实际按 P、Q 写入，证明排序逻辑生效；测试触发器暂停已写首条流水的事务，收货事务确实在商品锁上等待；两单各买 P 的 6 件争 10 件库存，只成交一单，最终剩 4 件，失败单未被标为完成。

### 2.4 并发控制

四组实验都在专用的简化库存表与单据表上做，P、Q 对应项目商品，S、R 对应销售完成与补货完成。

| 实验 | 现象 | 解释 |
|---|---|---|
| 写入等待 | A 扣 P 的 2 件不提交时 B 补货 5 件等待；A 提交后 P=13，A 回滚后 P=15 | B 等的是 P 的键级 X 锁；回滚轮中 A 的扣减与销售完成记录一并撤销，补货仍提交 |
| 脏读对照 | `READ UNCOMMITTED` 读到 15，A 回滚后为 10；`READ COMMITTED` 在 RCSI 关闭时等待后读 10，开启时直接读已提交的 10 | 脏读读到未提交值；RCSI 用行版本而非共享锁，因此不再等待，必要时加 `READCOMMITTEDLOCK` 才能再现等待 |
| 不可重复读对照 | `READ COMMITTED` 先读 10 再读 15；`REPEATABLE READ` 两次都是 10，B 的补货被阻塞到 A 提交 | 后一轮 A 保留键级 S 锁；该级别只保护本事务已读到的数据，幻读仍在 |
| 死锁与改进 | 反向更新时 B 收到 `1205`，结束后事务计数为 0；统一按编号顺序后 P=13、Q=12，两笔均提交 | 反向时 A 持有 P 等 Q、B 持有 Q 等 P，形成循环；统一顺序后 B 在 P 的键锁上等待，尚未锁住 Q，循环消失，普通等待仍可能存在 |

等待关系以 RCSI 关闭轮的实测为准：A 的 SPID 为 175，持有 P 的 X 锁并等待 Q；B 的 SPID 为 176，持有 Q 的 X 锁，随后在 `B2_REVERSE` 请求 P 并收到 `1205`。图与 DMV 快照见[第 13 周验收记录](../../db/results/week-13/README.md)。

## 3. 实验总结

四周的验收结果：

| 周次 | 覆盖内容 | 完整测试 |
|---|---|---|
| 10 | 存储过程、函数、调用约定 | 21 个逐项 SQL 用例 + 123 项 |
| 11 | 库存审计触发器、三类窗口查询 | 133 项 |
| 12 | 递归查询、两项业务事务 | 135 项 |
| 13 | 双会话实验、真实业务回归 | 138 项 |

最新一次完整验收为 **138 项通过，失败、错误、跳过均为 0**，测试状态恢复、临时登录清理与第六周历史产物审计均 PASS。

结论有四点：业务规则已经落到数据库，页面绕过规则写数据的路径被权限和过程封闭；三项窗口查询与递归查询都能对同一区间给出可核对的结果；两项事务在提交、重放和故障回滚三个方向都有实测证据；并发现象能定位到具体商品的锁与等待关系，反向访问的循环可用统一顺序消除。

边界如实说明：四组并发实验在简化的实验表上完成，真实业务路径只验证了商品更新顺序与一次双单争抢；`REPEATABLE READ` 不解决幻读；死锁的重试只做到「整笔重试并限次」的设计位置，没有做成常驻任务；第 10—13 周的数据库执行都在隔离副本或本机实验库完成，未做跨机复验与手工 SSMS 重放，技术结果不代表组员个人签收。

## 4. 分工与 AI 使用

按周负责与 review 的归属见[组内分工 v2.0](team-division-v2.0.md)：第 10 周与第 13 周由梁宇聪负责，第 11 周由黄智亮负责，第 12 周与展示起草由林泽群负责，其余组员负责 review。AI 协助、人工裁定、修改与验证结论见[AI 使用记录](../ai-usage-log.md)第 10—13 周。
