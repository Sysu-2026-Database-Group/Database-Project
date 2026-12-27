# 第 14 周结果文档：自然语言转 SQL 的六版迭代

本文件按 v1 → v6 的顺序记录每一版的改动、三次运行结果、关键证据和分版分析，并在 §10 汇总最终结论、适用范围与局限。

## 1. 方法与固定条件

| 项目 | 内容 |
| --- | --- |
| 模型 | `deepseek-flash`（DeepSeek V4.1 Flash） |
| 调用 | `https://api.deepseek.com/chat/completions`，OpenAI 兼容 |
| 参数 | `temperature=0`、`max_tokens=1024`、`thinking=disabled`、`response_format=json_object` |
| 上下文 | `db/week-14/schema-context.json`，21 表 / 158 字段，sha256 `6d1e8107…`（六版未变） |
| 题目 | 20 题（Q01—Q20），难度 L 4 / M 8 / H 8 |
| 判定 | 可执行 = JSON 合法 + 白名单 + 无执行错误；正确 = 行数、合计、排序与 `questions.json` 的锚点一致 |
| 重复 | 每版 3 次，同参数；温度 0 不保证逐字节一致 |
| 取证 | 每轮 `QNN.sql`、`QNN.meta.json`（原始响应）、`roundX.json`（参数与哈希）、`checks.json`（逐题断言） |

判定口径的两个例外：Q18 均值 `1.33` 与 `1.3333` 都算对；Q19 允许 4 行（仅有消费的会员）或 7 行（全部会员）。

文中的 SQL 片段为便于阅读做了节选，`...` 表示省略的部分；完整语句见对应 `roundX/QNN.sql`。

## 2. v1：初版模板

模板 sha256 `5ee815ea…`。规则 1—7：只用给定表字段、单条 SELECT、禁 DML、禁 `SELECT *`、日期半开、GROUP BY 完整、拒答形状。输出为固定 JSON（`sql / tables / conditions / assumptions`）。

| 运行 | 通过 | 失败题 | 关键现象 |
| --- | --- | --- | --- |
| `round1` | 19/20 | Q18 | 三日均值 1.00（应为 1.33） |
| `round1-rerun1` | 18/20 | Q17、Q18 | Q17 末行 17 / 775.73 |
| `round1-rerun2` | 18/20 | Q14、Q18 | Q14 用时间判过期，11 行 |

证据：`db/results/week-14/round1*/`、`round1-analysis.md`、`screenshots/v1/`（12 张）。

Q18 的关键片段（`round1/Q18.sql`）：

```sql
-- 净销量来自 ISNULL(销售数量,0) - ISNULL(退货数量,0)，两列都是 int
CAST(AVG(净销量) OVER (ORDER BY 日期
     ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS decimal(10,2))
-- 1.33 被 AVG(int) 截断为 1.00
```

Q14 的偶发写法（`round1-rerun2/Q14.sql`）：

```sql
WHERE [expires_at] < SYSDATETIME()   -- 11 行；正确写法是 status = N'已过期'（3 行）
```

**分析**

Q18 是唯一三次全错的题：`AVG(净销量)` 的入参是 `int`，SQL Server 返回整数，1.33 被截断成 1；同句的净收入是 `decimal`，所以 50.13 正确。错误只出现在末行，前两行碰巧是整数，人工只扫前两行容易放过。Q17 与 Q14 各错一次，属于结构重写和口径理解偏差，不是稳定缺陷。v1 说明：在只给结构、不给类型细节的提示下，模型能写完 20 题，但会在“整数截断”这类 SQL Server 语义上翻车。

## 3. v2：类型与排序

模板 sha256 `792b6181…`。只加两条：规则 8（整数聚合先 CAST，只改类型不改算式）、规则 9（排序用 id 兜底）。题目、上下文、输出格式均未动。

| 运行 | 通过 | 失败题 | 关键现象 |
| --- | --- | --- | --- |
| `round2` | 20/20 | — | Q18 = 1.3333 / 50.13 |
| `round2-rerun1` | 19/20 | Q16 | 首行 22.0000 / 1448.89，合计 2191.21 |
| `round2-rerun2` | 19/20 | Q16 | 同上 |

证据：`db/results/week-14/round2*/`、`round2-analysis.md`、`screenshots/v2/Q18-moving-average-fixed.png`。

Q18 的修正（`round2/Q18.sql`，先把数量转成小数再聚合）：

```sql
SELECT ... SUM(CAST(si.quantity AS decimal(19,4))) AS qty ...   -- 使净销量为 decimal
CAST(AVG(净销量) OVER (... ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS decimal(19,4))
-- 结果 1.3333 / 50.13
```

Q16 的放大写法（`round2-rerun1/Q16.sql`）：

```sql
JOIN sale_line AS sl
  ON sl.goods_id = si.goods_id
 AND sl.allocated_paid = sl.allocated_paid   -- 恒真条件，6 条明细 × 6 条派生行
-- 净销量 6→22，净收入 255.39→1448.89
```

**分析**

Q18 在三次里全部修好，且 v1 三次全错，修复方向明确。但复现暴露了 v2 自己的问题：Q16 两次出现“明细表按 `goods_id` 连汇总派生表 + 恒真条件”的写法，行数被放大到 6×6，净销量 6→22、净收入 255.39→1448.89。这条问题与 Q18 无关，v2 的两条规则也管不到，说明“修好一个错”不等于“没有别的错”。另外温度 0 下只有 5—6/20 条 SQL 与首跑逐字节相同，单次 20/20 不能当作稳定证据。

## 4. v3：展示优化（未采用）

模板 sha256 `a250a3a2…`。在 v2 上加展示精度与列完整性，目标是 Q07 的六位小数、Q17 的四位小数、Q18 的 1.3333、Q12 缺商品名称。

| 运行 | 通过 | 失败题 | 关键现象 |
| --- | --- | --- | --- |
| `round3` | 19/20 | Q17 | 末行 19 / 798.10 |
| `round3-rerun1` | 17/20 | Q16、Q17、Q18 | Q18 执行错「列名 'd' 不明确」 |
| `round3-rerun2` | 19/20 | Q16 | 397.82 |

证据：`db/results/week-14/round3*/`、`round3-analysis.md`。

Q17 的错配连接（`round3/Q17.sql`）：

```sql
LEFT JOIN return_line AS rl ON rl.sale_item_id = sl.sale_id
-- 明细编号连销售单号，退货被每条明细各配一次
-- 09-27 净销量 -4 / -210.80
```

Q18 的执行错误（`round3-rerun1/Q18.sql`）：

```sql
dates    AS (SELECT ... AS d ...)
line_net AS (SELECT ... AS d ...)
...
GROUP BY d        -- 列名 'd' 不明确（错误 209）
```

**分析**

展示目标本身达成了，但模型为了“加 CAST/补列”重写了整个查询，路径每次不同，带出不同结构错误：Q17 的退货用 `sale_id` 连明细集合，Q16 的分摊汇总写坏，Q18 甚至不可执行。三次没有一次全对，合计 55/60。对照 v2：Q17 与 Q18 在 v2 三次全对，到 v3 分别错 2 次与 1 次，属于课程要求的“首轮正确、修改后错误”样本；Q16 在 v2 只有 1/3 正确，不计入此类。结论是不采用，并留下一条方法论教训：**呈现类规则必须限定“只改 SELECT 列表”，否则会外溢到语义层**。这条教训后来写进了 v6。

## 5. v4：连接粒度

模板 sha256 `91494115…`。回到 v2 底板，只加规则 10（连接键与聚合粒度），目标是 v2 的 Q16。

| 运行 | 通过 | 失败题 | 关键现象 |
| --- | --- | --- | --- |
| `round4` | 19/20 | Q14 | Q16 = 4 / 255.39，633.30 |
| `round4-rerun1` | 20/20 | — | 同上 |
| `round4-rerun2` | 20/20 | — | 同上 |

证据：`db/results/week-14/round4*/`、`round4-analysis.md`、`screenshots/v4/Q16-net-revenue-fixed.png`。

Q16 的修正（`round4/Q16.sql`，明细对明细，再按商品汇总）：

```sql
ret AS (SELECT gri.sale_item_id, SUM(gri.quantity) AS return_qty,
               SUM(gri.refund_amount) AS refund_amount
        FROM dbo.goods_return_item gri GROUP BY gri.sale_item_id)
...
LEFT JOIN ret r ON r.sale_item_id = sa.sale_item_id
-- 4 / 255.39，合计 633.30
```

Q14 仍然偶发（`round4/Q14.sql`）：

```sql
WHERE r.expires_at < SYSDATETIME()   -- 11 行
```

**分析**

Q16 三次全对，恒真自连接与明细乘开被挡住。唯一失败是 Q14 一次按 `expires_at < SYSDATETIME()` 判过期，得到 11 行；这不是 v4 规则引起的（v1 复现里也出现过）。v4 说明“针对实际错误、只加一条规则”是有效的，但也暴露出另一件事：Q16 与 Q17 都涉及退款聚合，规则写得偏向某一题，另一题就可能被带偏。

## 6. v5：统一数据流与状态词

模板 sha256 `f7947a90…`。两条改动：

```text
规则 9/10 重写：明细对齐 → 行净额 → 按目标粒度汇总；
            删除“先聚合再连接”的二选一表述，补“不得在汇总与明细之间直接连接”
规则 11    状态词走 status；只有“到期时间已过”这类表述才用时间比较
```

| 运行 | 通过 | 失败题 | 关键现象 |
| --- | --- | --- | --- |
| `round5` | 20/20 | — | Q14 3 行；Q16 633.30；Q17 15 / 633.30 |
| `round5-rerun1` | 20/20 | — | 同上 |
| `round5-rerun2` | 20/20 | — | 同上 |

证据：`db/results/week-14/round5*/`、`round5-analysis.md`；过程探测在 `probe5*`、`probe5b*`、`probe5c*`。

统一数据流（`round5/Q17.sql`，Q16 走同一形状，只是分组键换成商品）：

```sql
sale_line AS (SELECT si.id AS sale_item_id, ..., CAST(s.sold_at AS date) AS sale_date ...)
ret       AS (SELECT sale_item_id, SUM(quantity) AS ret_qty,
                     SUM(refund_amount) AS ret_refund
              FROM dbo.goods_return_item GROUP BY sale_item_id)
line_net  AS (SELECT sl.sale_date, sl.quantity - ISNULL(r.ret_qty,0) AS daily_net_qty ...
              FROM sale_line sl LEFT JOIN ret r ON r.sale_item_id = sl.sale_item_id)
... GROUP BY sale_date ...   -- Q16 改成 GROUP BY goods_id
```

Q14 的状态过滤（`round5/Q14.sql`）：

```sql
WHERE status = N'已过期'      -- 3 行
```

**分析**

v4 的“先聚合再连接”与 Q17 需要的“明细对明细”是两条互相矛盾的启发式，模型每次采样会二选一，所以错误在 Q16 与 Q17 之间来回跳（probe5b 与 probe5c 的对照：一个 59/60、一个 58/60，失败点在两题之间互换）。改成一条统一路径后，两题走同一套写法，三次 60/60。这说明此前的反复不是模型能力问题，而是规则措辞在制造二选一。Q14 的状态词规则也在三次里稳定生效。

## 7. v6：展示收敛（最终版）

模板 sha256 `ee2a5604…`。在 v5 上加两条，并写明范围限制：

```text
规则 12  展示精度：金额/合计/平均两位小数，件数/单数整数；只作用于最终 SELECT 列表
规则 13  列完整性：题面点名的对象给“编号 + 名称”；只影响 SELECT 列表
护栏     不得为加 CAST 改写 FROM / JOIN / CTE，也不得改变聚合层级
```

| 运行 | 通过 | 失败题 | 展示核对 |
| --- | --- | --- | --- |
| `round6` | 20/20 | — | Q07 426.00；Q17 15 / 633.30；Q18 1.33；Q12 编号+名称 |
| `round6-rerun1` | 20/20 | — | 同上 |
| `round6-rerun2` | 20/20 | — | 同上 |

证据：`db/results/week-14/round6*/`、`round6-analysis.md`、`screenshots/v6/`（4 张）。

展示精度（`round6/Q07.sql`）：

```sql
CAST(SUM(si.quantity) AS int)                    AS 卖出件数
CAST(SUM(si.quantity * si.unit_price) AS decimal(19,2)) AS 原价金额合计
-- 426.00；不再出现 426.000000
```

列完整性（`round6/Q12.sql`）：

```sql
SELECT g.id AS 商品编号, g.name AS 商品名称, r.changed_at AS 最近变动时间,
       r.change_type AS 变动类型, r.stock_after AS 变动后数量
-- v5 只有“商品标识”，v6 补回名称
```

**分析**

v6 与 v5 同样是 60/60，但把 Q07、Q17、Q18 的小数位和 Q12 的缺列一并修掉，且三次都没有结构回归。与 v3 的区别在于范围约束：v3 只说“要两位小数”，模型顺手重写；v6 明确“只改输出列”，模型没有动主体结构。因此 v3 的失败不能归因于“展示规则本身危险”，而是缺少边界。v6 作为最终版，正确性与展示同时达标。

## 8. 复现性与方差

| 版本 | 三次通过 | 合计 | 与首跑逐字节相同的 SQL |
| --- | --- | --- | --- |
| v1 | 19、18、18 | 55/60 | 3/20、4/20 |
| v2 | 20、19、19 | 58/60 | 5/20、6/20 |
| v3 | 19、17、19 | 55/60 | 13/20、14/20 |
| v4 | 19、20、20 | 59/60 | 10/20、11/20 |
| v5 | 20、20、20 | 60/60 | 12/20、13/20 |
| v6 | 20、20、20 | 60/60 | 12/20、13/20 |

```text
温度 0 下同一模板每次约一半题目的 SQL 不同，但多数结果等价
稳定缺陷只有 Q18（v1 三次全错）；其余都是偶发，出现率 1/3—2/3
因此“某版更好”必须用多次运行和失败集合来判断，不能只看单次
```

详细汇总见 `db/results/week-14/reproducibility.md`。

## 9. 证据索引

| 内容 | 路径 |
| --- | --- |
| 模式上下文与校验 | `db/week-14/schema-context.json`、`scripts/week14_check_context.py`、`tests/test_week14_schema_context.py` |
| 题目集 | `db/week-14/questions.json` |
| 六版模板 | `db/week-14/prompt-v1.md` … `prompt-v6.md` |
| 版本推导 | `v2-from-v1.md`、`v4-from-v2.md`、`v5-from-v4.md`、`v6-from-v5.md` |
| 调用脚本 | `scripts/week14_nl2sql.py` |
| 运行产物 | `db/results/week-14/round1*` … `round6*`（每轮 20 SQL + meta + checks + run 参数） |
| 分轮分析 | `round1-analysis.md` … `round6-analysis.md` |
| 复现性汇总 | `db/results/week-14/reproducibility.md` |
| 截图 | `screenshots/v1/`（12）、`v2/`（1）、`v4/`（1）、`v6/`（4） |

## 10. 最终总结

### 10.1 结论的适用范围

本节结论仅来自本组实验：一个模型（`deepseek-flash`）、一个数据库（21 张业务表）、20 道题、每版重复 3 次、`temperature=0`。它说明的是“在这套上下文与题集下，提示模板如何影响模型输出”，不构成对模型能力的通用评估，也不直接外推到其他模型或数据规模。

### 10.2 模型调用中观察到的四类问题

```text
① 能写对，但不自检数量级
   Q16 行数放大到 6×6 时，模型正常返回 22 / 1448.89 / 合计 2191.21，
   没有报错、没有拒答，也没有在 assumptions 里提示“结果可能异常”
   Q17 出现 -4 / -210.80 时同样如此

② 倾向重写整个查询，而不是局部修改
   v3 只增加“小数两位、补名称”的输出要求，模型改写了 Q16/Q17 的聚合结构，
   三次运行 19/17/19，并出现一次不可执行（列名 'd' 不明确）

③ 对状态词与类型的边界不敏感
   Q14“已经过期”在 6 版 18 次运行里有 2 次写成 expires_at < SYSDATETIME()，得到 11 行而非 3 行
   Q18 的 AVG(int) 在 v1 三次全部截断（1.00），模型未主动加 CAST

④ 采样不稳定
   温度 0 下，v1/v2 重跑只有 3—6/20 条 SQL 与首跑逐字节相同（v6 为 12—13/20）；
   失败点在版本之间漂移（Q16 与 Q17 交替出现），单次 20/20 不能证明稳定
```

### 10.3 提示规则的作用与“严谨”的含义

本组实验中，规则改动对结果的影响是可测的：

```text
v2  加“整数聚合先 CAST”“id 兜底”两条 → Q18 从 3/3 错变成 3/3 对
v4  加“连接粒度”                      → Q16 从 2/3 错变成 3/3 对
v5  把“先聚合再连接”改为“明细对齐 → 行净额 → 目标粒度汇总”
                                      → Q16 与 Q17 同时稳定，60/60
v6  加展示规则，同时限定“只作用于最终 SELECT 列表、不得改结构”
                                      → 正确性保持 60/60，展示达标
```

反面对照同样明确：v3 的展示规则没有限定范围，55/60；probe5c 增加一条具体反例后，Q17 稳了而 Q16 掉到 1/3，58/60。由此，“严谨”在本组实验里可以落到四条：

```text
① 有作用域：每条规则说明它作用于输入、输出还是结构；展示规则必须附带“不得改结构”的护栏
② 有判据：用行数不等式、小数位、关键字这类可检查的条件，少用“合理”“尽量”
③ 无冲突：避免让模型在两条互斥的启发式之间二选一（“先聚合”与“明细对明细”曾导致错误在 Q16/Q17 间来回跳）
④ 有例外：把“状态词走 status、时间词才用时间”这类边界写清，而不是只给正面要求
```

同时需要说明：规则不能替代验证。模型对“自身结果是否放大了十倍”没有判断力，Q16 与 Q17 的异常都是外部断言发现的；把规则写严谨，只降低出错概率，不能取消检查。

### 10.4 两轮主对比与附加轮的关系

```text
课程要求的两轮：v1 → v2
  首轮 19/20，第二轮 20/20；Q18 在 v1 三次全错、v2 三次全对
  该结论在 3 次重复下稳定，是本组最可靠的一条改进

附加轮：v3 → v6
  起因是复现中发现 v2 自身存在 Q16 的偶发放大
  v3 证明“只加输出要求会破坏结构”；v4 修 Q16；v5 统一数据流并加状态词；
  v6 在 v5 基础上收敛展示，并补上“只改 SELECT 列表”的护栏
  附加轮不计入课程的两轮统计，但解释了 v2 之后为何还需迭代
```

### 10.5 可复用的做法

```text
上下文      从库导出 JSON，并用脚本与 INFORMATION_SCHEMA 逐项比对（10 个测试）
输出契约    固定 JSON 字段 + 白名单（只允许单条 SELECT/WITH）+ 事务内执行并回滚
判定        外部断言（行数、合计、排序、位数）+ 人工核对，不依赖模型自述
迭代        一次只改一条规则，并在文档里保留“问题 → 规则”的映射
复现        每版 3 次，记录失败集合与 SQL 哈希；不以单次通过率下结论
```

### 10.6 局限

```text
题量      20 题，超出课程 12—15 的要求；高阶题只有 5 道
场景      单库单门店，统计口径集中在销售、退货与资金
模型      只测了 deepseek-flash，未与其他模型对照
重复      每版 3 次，足以暴露“单次不可靠”，但不足以给出稳定的错误率估计
未覆盖    上下文未提供 report.fn_* 函数，净额类题目均由模型手写分摊；
          Q19 的行范围（含 0 消费会员）题面未限定，两种结果都判为可接受
```

在这些限制内，本组可以确认的是：Q18 的修复稳定；Q16、Q17、Q14 的问题在统一规则后消失；展示规则只有在明确限定作用域时才不引发结构回归。

