# Week11 工作思路总结

## 1. 库存审计触发器

### 1.0 给组长看的人工思路

任务要求设计针对“库存”操作的触发器，当库存发生增删改时进行校验，并且记录历史和操作来源。那我们首先就去寻找与库存相关的实体，最终落到了两点：goods和stock_movement两张表，前者是绝对的库存数据库，而后者是记录库存变动的信息和来源。当真实发生库存变动的业务时，程序会对两个表都进行修改，而且顺序是先改goods后改stock_movement。因此，如果仅仅设计触发器，不管是挂在goods上还是stockmovement上，都无法同时对两张表进行检查，均无法防止只改其一另一个不改的情况。所以我的思路不是用触发器来实现校验库存改动，而是把所有对库存的变更的操作封装为usp和function，且对于Web角色，只有拥有权限的角色可以执行这些usp，这样可以保证一点：Web角色不可能绕过usp直接修改两张表。而这些usp能保证所有操作的封装完整性，发生意外时可以自动回滚。最终实现的结果就是，对于Web角色，只有拥有权限的角色，可以使用usp来修改库存goods，并且对应的历史信息和操作来源都会同时记录在stockmovement里。保证的核心依据是Web角色的权限、以及usp设计的封装性和校验回滚操作。缺点：非Web角色，比如说sql程序员，可以绕过usp直接修改goods表和stockmovement表。同时，为了满足作业提到的“触发器”思想，我额外设置了一个挂在stockmovement的触发器，用于检验usp操作后两张表是否真的合法修改了，而goods表没挂触发器，因为usp执行顺序是先改goods后stockmovement。这个触发器的设计纯粹是为了满足作业要求（虽然我已经问过助教可以不加触发器），并且确实也没法防止直接改goods这种情况。

> 以上为原始思考；准确口径见 `1.1—1.3`，特别是“函数不承担库存写入”和“触发器只做重复校验”。

### 1.1 设计思路

- 库存相关实体：`goods` 保存当前物理库存，`stock_movement` 保存变化历史和来源。
- 排查发现 `stock_movement` 原来只有 `quantity`（变化量），缺少 `stock_before`、`stock_after`，无法完整记录调整前后库存；因此补充这两个字段，并设计对应迁移和测试。
- 真实库存变化统一由 `usp_adjust_stock` 完成，同一事务内先更新 `goods.stock_total`，再插入 `stock_movement`。
- 只做校验的单个触发器只能看到一半：挂在 `goods` 上时流水未写，挂在 `stock_movement` 上时 `goods` 已改。
- 未让触发器反向写另一张表，因为会引入上下文传递、递归和重复写入，且与现有单一入口设计重复。
- 主保障是：`usp_adjust_stock` 单一入口 + Web 角色权限 + 同一事务提交/回滚；函数只读，不承担库存写入。
- 额外在 `stock_movement` 挂触发器做数据库层重复校验；`goods` 不挂，因为写入顺序是 `goods → stock_movement`。

### 1.2 实际落地

> 以下为关键代码片段，省略完整参数校验、来源列互斥和部分约束细节；完整实现见 `db/schema.sql`、`db/procedure.sql`、`db/trigger.sql` 和迁移脚本。

#### 1.2.1 表结构

`db/schema.sql`：

```sql
-- stock_movement 新增字段
stock_before INT NOT NULL,
stock_after  INT NOT NULL,
quantity     INT NOT NULL,  -- 保留为差值

CONSTRAINT CK_stock_movement_bounds
    CHECK (stock_before >= 0 AND stock_after >= 0),
CONSTRAINT CK_stock_movement_delta
    CHECK (quantity = stock_after - stock_before),
CONSTRAINT CK_stock_movement_source CHECK (
    (change_type = N'购入' AND stock_after > stock_before AND request_id IS NOT NULL)
 OR (change_type = N'卖出' AND stock_after < stock_before AND sale_id IS NOT NULL)
 OR (change_type = N'退货' AND stock_after > stock_before AND return_item_id IS NOT NULL)
 OR (change_type = N'损坏' AND stock_after < stock_before AND note IS NOT NULL)
)
```

#### 1.2.2 库存写入过程

`db/procedure.sql` 的 `api.usp_adjust_stock`：

```sql
SELECT @stock = stock_total, @reserved = reserved_qty
FROM dbo.goods WITH (UPDLOCK, HOLDLOCK)
WHERE id = @goods_id;

DECLARE @new_stock bigint = CONVERT(bigint, @stock) + @delta;
DECLARE @new_reserved bigint = @reserved;  -- 取货时另行调整

UPDATE dbo.goods
SET stock_total = @new_stock,
    reserved_qty = @new_reserved
WHERE id = @goods_id;

INSERT dbo.stock_movement(
    goods_id, change_type,
    stock_before, stock_after, quantity,
    note, changed_by, changed_at,
    request_id, sale_id, return_item_id
)
VALUES(
    @goods_id, @change_type,
    @stock, @new_stock, @delta,
    @reason, @employee_phone, COALESCE(@changed_at, SYSDATETIME()),
    CASE WHEN @change_type = N'购入' THEN @source_id END,
    CASE WHEN @change_type = N'卖出' THEN @source_id END,
    CASE WHEN @change_type = N'退货' THEN @source_id END
);
```

调用方：

```text
采购收货 / 报损 → usp_operation_write
销售 / 取货     → usp_sale_commit
退货回收        → usp_return_recover
```

以上写入与调用方业务在同一事务；流水插入失败，`goods` 更新一起回滚。

#### 1.2.3 触发器

`db/trigger.sql`：

```sql
CREATE OR ALTER TRIGGER dbo.tr_stock_movement_guard
ON dbo.stock_movement
AFTER INSERT
AS
BEGIN
    SET NOCOUNT ON;

    -- 1. 行内数量校验
    IF EXISTS (
        SELECT 1
        FROM inserted i
        WHERE i.stock_before < 0
           OR i.stock_after < 0
           OR i.quantity <> i.stock_after - i.stock_before
    )
        THROW 52401, N'库存流水前后数量或差值不合法。', 1;

    -- 2. 本次每个商品最后一条流水的 after = goods 当前库存
    IF EXISTS (
        SELECT 1
        FROM (
            SELECT i.goods_id, i.stock_after,
                   ROW_NUMBER() OVER (
                       PARTITION BY i.goods_id
                       ORDER BY i.id DESC
                   ) AS rn
            FROM inserted i
        ) latest
        JOIN dbo.goods g ON g.id = latest.goods_id
        WHERE latest.rn = 1
          AND latest.stock_after <> g.stock_total
    )
        THROW 52403, N'库存流水与商品当前库存不一致。', 1;
END;
```

安装顺序：

```text
样例流水和 stock_before/stock_after 迁移完成后安装
project_runner 纳入 setup
doctor 检查触发器存在且启用
```

#### 1.2.4 存量迁移

`db/migration-stock-before-after.sql` 对旧流水反向累计回填：

```sql
;WITH ordered AS (
    SELECT m.id, m.goods_id, m.quantity,
           SUM(m.quantity) OVER (
               PARTITION BY m.goods_id
               ORDER BY m.changed_at DESC, m.id DESC
               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
           ) AS qty_from_latest
    FROM dbo.stock_movement m
)
UPDATE m
SET stock_before = g.stock_total - o.qty_from_latest,
    stock_after  = g.stock_total - (o.qty_from_latest - m.quantity)
FROM dbo.stock_movement m
JOIN ordered o ON o.id = m.id
JOIN dbo.goods g ON g.id = m.goods_id;
```

迁移后校验非负和差值，全部通过才设置 `NOT NULL` 并重建约束；重复执行按迁移键跳过。

#### 1.2.5 边界

- 触发器只覆盖 `stock_movement` 插入路径；直接 `UPDATE goods` 不触发。
- 触发器不检查历史流水链是否连续；链式对账由 `db/checks/verify.sql` 和 `db/regression.sql` 负责，避免测试/迁移中的合法库存截面被误判。
- Web 角色不能直接写 `dbo` 表；`dbo`/sysadmin 仍可绕过触发器和过程。

### 1.3 测试验证

**测试准备**

- 测试文件：`db/tests/week-11-trigger.sql`。
- 固定 `@before = 10`，选取可容纳该库存的商品，读取一条采购单和一名员工。
- 每个用例单独开事务，结束回滚，不污染样例数据。
- 先确认 `tr_stock_movement_guard` 存在且未禁用，否则直接报错。

**用例与结果**

| 用例 | 操作 | 预期 | 实际 |
|---|---|---|---|
| W11-T01 单条插入 | goods 先置 10，再改 11；插入购入流水 10 → 11 | 触发器通过 | PASS |
| W11-T02 单条修改 | goods 先置 10，再减到 9；插入损坏流水 10 → 9 | 触发器通过 | PASS |
| W11-T03 多条插入 | goods 置 12；一次插入 10 → 11、11 → 12 两条流水 | 两行均通过 | PASS |
| W11-T04 非法插入 | 未将 goods 调整为 11，直接插入 10 → 11 的购入流水 | 触发器拒绝 | `52403` |

- T04 的 `CATCH` 只接受 `52401`、`52403`、`547`，实际命中 `52403`；其他错误会继续抛出。
- T03 验证了 `inserted` 多行处理，不是只检查一行。
- 正常业务回归：采购收货、销售、退货回收、报损均经 `usp_adjust_stock`，流水前后数量与 `goods` 变化一致。

**证据**

```text
db/trigger.sql
db/tests/week-11-trigger.sql
db/results/week-11/sql-results/50-week11-trigger-cases.log
db/results/week-11/screenshots/09-inventory-ledger.png
```

完整测试 133 通过，失败 0、错误 0、跳过 0；Week6 artifact audit PASS。

## 2. 订单完成规则

### 2.0 人工思路

作业要求当“订单状态”变成“完成”时，用触发器来检验订单相关表的内容，但是我们项目实际的sale.status里，只有“已付、部分退款、完全退款”三种，没有“已完成”，换句话说，当sale和sale_item表新增某一项时，就已经是在已完成的语境下修改的了。此时可以把触发器直接挂在表上，但是又会遇到问题：我们对sale修改的usp里，先改sale后改sale_item，然后继续改库存、积分等等表，所以仅仅靠触发器来检查（触发器校验时机是对应表发生指定更改时），只能用“usp操作最后面修改的表”来挂触发器，才能检查全部，这样的设计是不合理的，也难以避免漏洞绕过。因此，在询问助教确认可以不做触发器后，我的决定是：不对sale和sale_item设置触发器，因为触发器涉及其他表的内容更新校验和时机问题。转而去思考任务本质：保证订单完成时，相关表的更新是同步的，并且保证去重性。我的思路依旧是沿用usp的封装和回滚设计，在对订单修改的usp里，把对sale、sale_item、库存、积分、资金等等表的操作都封装在一起commit，并且同样设置Web角色权限来限制操作者，这样就能保证相关表的内容是一致修改的。同时，为了防止重复完成，我设置了request_key来实现，这个东西是同一次commit唯一存在的类似id的属性，每次调用usp_sale_commit时先检查这个key有没有写。

> 以上为原始思路；原话中的“完全退款”对应系统枚举“已全退”。准确语义见 `2.1—2.6`，`request_key` 是请求幂等键，不是订单 id。

### 2.1 实现口径

- `sale.status` 存在，但只有 `已付 / 部分退款 / 已全退`，是支付/退款状态，不是订单完成状态；没有 `已完成` 枚举或状态转换。
- 经助教确认，不新增“已完成”状态或触发器；订单完成以 `usp_sale_commit` 成功提交为语义。
- 过程校验明细、商品、数量、库存、金额、积分、报价和预订状态。
- 请求键防同一次提交重试；预订行锁 + `UX_sale_reservation_id` 防同一预订重复取货。

### 2.2 事务结构

`usp_sale_commit` 的核心顺序：

```text
BEGIN TRAN
  INSERT sale
  INSERT sale_item
  逐行 EXEC usp_adjust_stock（卖出/取货）
  写 point_movement / 更新 member
  写 fund_flow
  写 api.sale_request
COMMIT
```

任意一步失败：

```text
CATCH → ROLLBACK
→ sale、sale_item、库存、积分、资金全部撤销
```

因此没有“已创建但未完成”的可提交销售单。

### 2.3 请求键

`api.sale_request`：

```sql
PRIMARY KEY(employee_phone, request_key)
UNIQUE(sale_id)
```

`usp_sale_commit` 写入前先锁记录：

```sql
SELECT @oldhash = payload_hash, @result = result_json
FROM api.sale_request WITH (UPDLOCK, HOLDLOCK)
WHERE employee_phone = @employee_phone
  AND request_key = @request_key;
```

行为：

```text
没有记录           → 正常创建订单
有记录，内容相同   → 返回原 result_json，不再插单
有记录，内容不同   → 52106 拒绝
```

它防的是“同一次提交被重试”，不是不同请求键的两次独立下单。

### 2.4 预订取货去重

取货场景额外做：

```sql
SELECT @reservation_status = status
FROM dbo.reservation WITH (UPDLOCK, HOLDLOCK)
WHERE id = @reservation_id;

IF @reservation_status <> N'有效'
    THROW 52502;
```

同时存在：

```sql
CREATE UNIQUE INDEX UX_sale_reservation_id
ON dbo.sale(reservation_id)
WHERE reservation_id IS NOT NULL;
```

保证同一预订最多生成一张销售单。

### 2.5 权限

Web 应用角色：

```text
不能直接写 sale / sale_item / goods / stock_movement
只能执行被授权的 usp
```

正常路径：

```text
角色权限
  → usp_sale_create / usp_pickup_create
  → usp_sale_commit
  → 过程内部完成校验和写入
```

`usp_sale_commit` 本身不直接授权给应用角色；它由销售/取货入口调用。

### 2.6 测试验证

- 正常销售：`sale`、`sale_item`、库存、积分、资金一次提交。
- 非法输入：明细为空、数量非法、商品不存在、库存不足、积分超限。
- 同键重试：返回原结果，不生成第二张单。
- 同键异内容：`52106` 拒绝。
- 同预订重复取货：状态检查 + 唯一索引拒绝。
- 失败注入：库存/积分写入后触发错误，整笔回滚。
- 销售单实际 9 笔：5 已付、2 部分退款、2 已全退。

证据：

```text
tests/test_sales.py
db/results/week-11/screenshots/10-sale-list.png
完整测试 133 通过
```

## 3. 排名查询

### 3.0 设计思路

#### 3.0.1 三个指标的语义

| 指标 | 参数 | 计算 | 业务含义 |
|---|---|---|---|
| 净销量 | `quantity` | 销售数量 − 退货数量 | 商品真实卖出的件数 |
| 净收入 | `revenue` | 整单实收按行原价分摊 − 退货退款 | 商品对真实收入的贡献 |
| 净订单数 | `orders` | 总订单数 − 全部退完的订单数 | 商品被订单真正留下的覆盖 |

三者回答不同问题：

```text
净销量高 → 周转快、补货优先
净收入高 → 收入贡献大、陈列/促销优先
净订单数高 → 需求覆盖面广、复购/连带更好
```

同一商品可能在不同指标下排名不同，所以不能只保留一个指标。

#### 3.0.2 退货归属

```text
统计日期：按 sale.sold_at，包含起止当天
退货归属：按原销售归集，不看退货日期
退货订单：该商品在该订单中全部退完，才算 returned_orders
```

例子：

```text
9 月卖出某商品 3 件
10 月全部退货
统计 9 月时仍要扣掉这 3 件
```

这样得到的是“这批销售最终净卖了多少”，而不是“9 月卖出、10 月才退”的两套口径。

#### 3.0.3 净收入分摊

`fund_flow` 只有整单金额，没有 `goods_id`/`sale_item_id`，不能直接做商品收入排名。

因此按原价占比分摊：

```text
该行原价金额 = sale_item.quantity × sale_item.unit_price
该行分摊实收 = sale.paid_amount × 该行原价金额 / sale.subtotal_amount
该行净收入 = 该行分摊实收 − 该行退款金额
```

其中：

```text
sale.paid_amount 已扣折扣和积分抵扣
goods_return_item.refund_amount 是行级退款
```

#### 3.0.4 排序与并列

业务名次用：

```sql
RANK() OVER (ORDER BY 指标值 DESC)
```

保留并列：

```text
1, 1, 3, 4
```

展示顺序用：

```sql
ROW_NUMBER() OVER (ORDER BY 指标值 DESC, goods_id)
```

`goods_id` 只做 tie-breaker，不改变业务名次；`DENSE_RANK` 不使用。

#### 3.0.5 输入与输出

输入：

```text
@from_date
@to_date
@metric = quantity | revenue | orders
```

输出：

```text
goods_id
goods_name
net_quantity
gross_sales_amount
net_revenue
total_orders
returned_orders
metric_rank
display_order
```

`total_orders` 和 `returned_orders` 展示，`net_orders` 只用于排名。

### 3.1 SQL 实现

数据对象：

```text
report.fn_product_sales_rank(@from_date,@to_date,@metric)
```

CTE 分层：

```text
sale_lines：销售明细、原价金额、整单实收、销售日期
item_paid：按原价占比分摊实收
returns：按 sale_item_id 汇总退货数量与退款
item_net：净销量、净收入、是否全部退完
product：按商品汇总，计算 total_orders / returned_orders / net_orders
ranked：RANK 业务名次 + ROW_NUMBER 展示顺序
```

关键点：

```text
日期过滤作用在 sale.sold_at
returns 不按退货日期过滤
subtotal_amount = 0 的行分摊为 0，避免除零
```

### 3.2 测试验证

SQL 用例：

```text
W11-W01 净销量、净收入、全退商品、总订单/退货订单基线
W11-W02 三种指标可切换，净订单数不为负
W11-W03 空区间、反序日期
W11-W04 名次和展示序号合法
```

实际结果：

```text
净收入第 1：SQL Server 实战 255.39
净销量第 1：SQL Server 实战 4 件
百年孤独、拾光钥匙扣净销量并列第 2
净订单数：SQL Server 实战第 1，多商品并列第 3
```

证据：

```text
db/function.sql
db/tests/week-11-ranking.sql
db/results/week-11/sql-results/47-week11-ranking-cases.log
```

完整测试 133 通过，失败 0、错误 0、跳过 0。

## 4. 累计值查询

### 4.0 设计思路

累计值不是区间总额，而是逐行累加：

```text
第 1 行：截至第 1 行
第 2 行：截至第 2 行
...
最后一行 = 区间总额
```

两种模式：

| 模式 | 行粒度 | 排序字段 | 累计含义 |
|---|---|---|---|
| 按日期 | 每个销售日期一行 | `sold_date` | 随时间累计 |
| 按商品 | 每个商品一行 | `net_revenue DESC, goods_id` | 按收入贡献累计 |

两种模式都同时返回：

```text
累计净销量
累计净收入
```

口径与排名一致：

```text
净销量 = 销售数量 − 退货数量
净收入 = 整单实收按行原价分摊 − 退货退款
退货按原销售归集，不按退货日期
```

日期模式只返回有销售的日期，不补零；这与移动平均的 3 日窗口不同。

商品模式选择 `net_revenue DESC, goods_id`：

```text
按净收入降序累计 → 头部商品贡献
按 goods_id 累计 → 只是按档案编号加总，没有业务意义
```

### 4.1 SQL 实现

日期模式：

```sql
SELECT sold_date,
       SUM(daily_net_quantity) OVER (
           ORDER BY sold_date
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS cumulative_net_quantity,
       SUM(daily_net_revenue) OVER (
           ORDER BY sold_date
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS cumulative_net_revenue
FROM daily
```

商品模式：

```sql
SELECT goods_id,
       SUM(net_quantity) OVER (
           ORDER BY net_revenue DESC, goods_id
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS cumulative_net_quantity,
       SUM(net_revenue) OVER (
           ORDER BY net_revenue DESC, goods_id
           ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW
       ) AS cumulative_net_revenue
FROM product
```

数据对象：

```text
report.fn_cumulative_sales_by_date(@from_date,@to_date)
report.fn_cumulative_sales_by_product(@from_date,@to_date)
```

CTE 分层：

```text
日期模式：daily → 按 sold_date 累计
商品模式：product → 按 net_revenue DESC, goods_id 累计
```

### 4.2 测试验证

SQL 用例：

```text
W11-C01 按日期累计：单调不减，最后一行等于总净额
W11-C02 按商品累计：单调不减，最后一行等于总净额
W11-C03 空区间：返回空集
```

实际结果：

```text
按日期最终：15 件 / 633.30 元
按商品最终：633.30 元
商品第 1 行：SQL Server 实战 255.39
商品第 2 行累计：402.39
```

证据：

```text
db/tests/week-11-cumulative.sql
db/results/week-11/sql-results/48-week11-cumulative-cases.log
```

完整测试 133 通过，失败 0、错误 0、跳过 0。

## 5. 移动平均查询

### 5.0 设计思路

窗口：

```text
指定日期 + 前 2 个日历日，共 3 天
```

不是“今天往前 3 天”，也不是“最近 3 笔订单/3 个月”。

排序：

```text
ORDER BY sale_date
```

补 0：

```text
没有销售的日期也生成一行
当日净销量/净收入为 0
```

计算：

```text
3 日平均净销量 = 窗口内每日净销量之和 / 3
3 日平均净收入 = 窗口内每日净收入之和 / 3
```

两个指标同时输出，口径与排名/累计一致：

```text
净销量 = 销售数量 − 退货数量
净收入 = 整单实收按行分摊 − 退货退款
```

函数本身不依赖“今天”；指定日期合法性和未来日期由调用方校验。

### 5.1 SQL 实现

日期序列：

```sql
WITH date_spine AS (
    SELECT DATEADD(day,-2,@as_of_date) AS sale_date
    UNION ALL
    SELECT DATEADD(day,1,sale_date)
    FROM date_spine
    WHERE sale_date < @as_of_date
)
```

每日净额：

```sql
daily AS (
    SELECT sold_date,
           SUM(net_quantity) AS daily_net_quantity,
           SUM(net_revenue) AS daily_net_revenue
    FROM report.fn_sales_net_lines(
        DATEADD(day,-2,@as_of_date),
        @as_of_date
    )
    GROUP BY sold_date
)
```

补 0：

```text
date_spine LEFT JOIN daily
没有匹配的日期，日值置 0
```

窗口平均：

```sql
AVG(daily_net_quantity) OVER (
    ORDER BY sale_date
    ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
)
```

因为日期序列每天一行，`ROWS 2 PRECEDING` 等价于最近 3 个日历日。

数据对象：

```text
report.fn_moving_average_sales(@as_of_date)
```

返回：

```text
sale_date
daily_net_quantity
daily_net_revenue
moving_avg_3d_quantity
moving_avg_3d_revenue
```

三行中前两行窗口未满，平均值按已有天数计算；调用方取最后一行作为指定日期的完整 3 日均值。

### 5.2 测试验证

SQL 用例：

```text
W11-M01 固定 3 行，日期为指定日期及前 2 天
W11-M02 指定日期的 3 日均值 = 三天日值之和 / 3
W11-M03 无销售窗口返回 3 行 0 值
W11-M04 跨月窗口仍为 3 个日历日
W11-M05 空日期返回空集
```

实际结果：

```text
指定 2026-09-27：
窗口 09-25 ~ 09-27
每日净销量 1 / 3 / 0
3 日平均净销量 1.33
3 日平均净收入 50.13
```

证据：

```text
db/tests/week-11-moving-average.sql
db/results/week-11/sql-results/49-week11-moving-average-cases.log
```

完整测试 133 通过，失败 0、错误 0、跳过 0。


