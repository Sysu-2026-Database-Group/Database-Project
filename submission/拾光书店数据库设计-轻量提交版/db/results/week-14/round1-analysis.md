# 第 14 周首轮分析与问题记录

对应 `db/week-14/prompt-v1.md` 与 `db/week-14/questions.json`（20 题）。本文件记录首轮生成、执行、判定与问题归类；第二轮完成后另出对比记录。

## 1. 运行环境

| 项目 | 值 |
| --- | --- |
| 模型 | `deepseek-flash`（DeepSeek V4.1 Flash） |
| 接口 | `https://api.deepseek.com/chat/completions`，OpenAI 兼容 |
| 参数 | `temperature=0`，`max_tokens=1024`，`thinking=disabled`，`response_format=json_object` |
| 上下文 | `schema-context.json`，21 表 / 158 字段，sha256 `6d1e8107…` |
| 模板 | `prompt-v1.md`，sha256 `5ee815ea…` |
| 时间 | 2026-12-13 06:08 UTC，20 次调用 |
| 用量 | 输入 358,733 / 输出 5,727 tokens |
| 数据库 | `ShiguangBookstoreWeek7StockCheck20261121` |

## 2. 判定口径

```text
可执行 = JSON 合法、通过白名单、在测试库执行无错误
正确   = 在可执行基础上，行数、关键合计、排序与 questions.json 的 expected 一致
人工修改 = 首轮未做任何改写，保留模型原始 SQL；改写在第二轮后统一记录
```

注意：`expected` 里的行数是当前库快照；`Q14` 的过期天数随日期增长，只校验行数与公式。

## 3. 统计

```text
题目 20   可执行 20   正确 19   错误 1
问题类型分布：统计（整型截断）1；口径歧义（记备注，不判错）1；其余 18 题无问题
```

## 4. 逐题记录

| # | 难度 | 文件 | 执行结果 | 判定 | 问题类型 / 备注 |
| --- | --- | --- | --- | --- | --- |
| Q01 | L | `round1/Q01.sql` | 7 行 | 正确 | — |
| Q02 | L | `round1/Q02.sql` | 2 行（6、7） | 正确 | — |
| Q03 | H | `round1/Q03.sql` | 5 行，4 条有其他来源单号 | 正确 | — |
| Q04 | M | `round1/Q04.sql` | 4 行、3 张单 | 正确 | — |
| Q05 | H | `round1/Q05.sql` | 8 行，退款合计 414.50 | 正确 | — |
| Q06 | M | `round1/Q06.sql` | 4 行，首行 3 单 / 1027.00 | 正确 | 隐患：内连接会丢无明细采购单（当前 0 张） |
| Q07 | M | `round1/Q07.sql` | 7 行，首行 6 件 / 426.00 | 正确 | — |
| Q08 | L | `round1/Q08.sql` | 金 4 人 / 均 42.75，银 3 人 / 均 237 | 正确 | 隐患：从 member 分组，零会员档位不出现 |
| Q09 | M | `round1/Q09.sql` | 6 行，收 3997.50 / 付 2732.50 / 净 1265.00 | 正确 | — |
| Q10 | L | `round1/Q10.sql` | 5 行，顺序 2→8→9→1→10 | 正确 | — |
| Q11 | M | `round1/Q11.sql` | 2 行（6、7） | 正确 | — |
| Q12 | H | `round1/Q12.sql` | 8 行，一商品一行 | 正确 | — |
| Q13 | M | `round1/Q13.sql` | 9 行，合计 1043.10 | 正确 | — |
| Q14 | M | `round1/Q14.sql` | 3 行 | 正确 | 原“隐患”经复核作废：题面问的是状态“已过期”，按状态判定正确 |
| Q15 | M | `round1/Q15.sql` | 10 行、8 张预订 | 正确 | 隐患：内连接会丢无明细预订（当前 0 张） |
| Q16 | H | `round1/Q16.sql` | 7 行，255.39 起，合计 633.30 | 正确 | — |
| Q17 | H | `round1/Q17.sql` | 9 行，末行 15 / 633.30 | 正确 | — |
| Q18 | H | `round1/Q18.sql` | 3 行；净收入均值 50.13 对，净销量均值 1.00 | **错误** | 统计：`AVG(int)` 截断，应为 1.33 |
| Q19 | H | `round1/Q19.sql` | 7 行，首位 689.70 | 正确（口径备注） | 题面未限定“有消费的会员”，列出 7 人含 3 个 0 |
| Q20 | H | `round1/Q20.sql` | 10 行，8 一致 / 2 无流水 / 0 不一致 | 正确 | — |

## 5. Q18 错误详析

```sql
AVG(净销量) OVER (ORDER BY 日期 ROWS BETWEEN 2 PRECEDING AND CURRENT ROW)
```

`净销量` 为 `int`，SQL Server 的 `AVG(int)` 返回整数：`(1+3+0)/3 = 1.33` 被截断为 `1`。
同句中的净收入是 `decimal`，所以 50.13 正确。修正方式：`CAST(净销量 AS decimal(10,2))` 后再 `AVG`。

归类：统计错误（聚合结果类型），不是语法、连接或日期边界问题。

## 6. 人工修改记录（首轮）

首轮没有改写模型的原始 SQL，`round1/QNN.sql` 保持模型输出原样；下表是逐题核对后给出的修改建议，用于记录问题类型和后续提示改进。是否落地由人工决定，落地后需在第二轮前复核。

| 题 | 问题类型 | 现象 | 建议改法 | 影响首轮判定 | 纳入 v2 |
| --- | --- | --- | --- | --- | --- |
| Q18 | 统计（聚合类型） | `AVG(int)` 截断，1.33 变 1.00 | `AVG(CAST(净销量 AS decimal(10,2)))` 或 `SUM(...)/3.0` | **是（判错）** | 是 |
| Q06 | 连接条件 | 内连接会丢“已审批但无明细”的采购单 | 改 `LEFT JOIN purchase_request_item`，金额用 `ISNULL` | 否（当前 0 张） | 否（会扩大行范围） |
| Q15 | 连接条件 | 内连接会丢“无明细”的预订 | 改 `LEFT JOIN reservation_item` | 否（当前 0 张） | 否（会扩大行范围） |
| Q08 | 分组起点 | 从 `member` 分组，零会员卡档位不出现 | 从 `card_type` 起 `LEFT JOIN member` | 否（当前两档都有人） | 否（题面未要求含零档位） |
| Q14 | 日期口径（记录有误） | 曾建议按时间判断；复核后确认题面问的是状态“已过期”，原写法正确 | 保留状态过滤；仅当题面要求“按到期时间”时才改 | 否（保留原判） | 否（建议作废） |
| Q03 | 排序稳定性 | `ORDER BY changed_at` 无并列处理，同秒流水顺序不定 | 补 `, sm.id DESC` | 否 | 是（风险） |
| Q12 | 取最新口径 | 以 `changed_at` 优先排序，同秒时可能取错条目 | 改按 `id DESC` 取最新 | 否 | 是（风险） |
| Q20 | 取最新口径 | 同上 | 同上 | 否 | 是（风险） |
| Q16 | 分摊精度 | 逐行分摊不 `ROUND`，靠最终 `SUM` 收敛 | 需展示单行分摊时补 `ROUND(...,2)` | 否（合计 633.30 已对） |
| Q17 | 分摊精度 | 同上 | 同上 | 否（末行 15 / 633.30 已对） |
| Q04 | 口径备注 | 含已全退的销售单 | 题面未禁止；若要“有效消费”需加状态条件 | 否（备注） |
| Q10 | 口径备注 | 把“库存”理解为可售量 | 当前 `reserved_qty` 全为 0，两种读法结果相同 | 否（备注） |
| Q19 | 行范围 | 列出全部 7 名会员，含 3 个 0 消费 | 题面未限定；只保留有消费的为 4 行 | 否（备注） |

Q18 修正后的写法（供第二轮核对）：

```sql
CAST(AVG(CAST(净销量 AS decimal(10,2))) OVER (
    ORDER BY 日期 ROWS BETWEEN 2 PRECEDING AND CURRENT ROW
) AS decimal(10,2)) AS 净销量三日移动平均
```

说明：以上改动中，只有 Q18 影响首轮“正确/错误”的判定；其余属于稳健性或口径备注。第二轮通过提示规则吸收这些改动，不直接改写首轮文件，保证两轮对比的是“同一批题 + 同一份模型输出”。

## 7. 结论与下一步

```text
首轮 19/20：基础题全对，高阶题只有 Q18 因整型截断出错
逐题核对另记录 10 处稳健性/口径问题（Q03/Q04/Q06/Q08/Q10/Q12/Q15/Q16/Q17/Q19），均不影响首轮判定；Q14 的原建议经复核作废
说明模型能力足够，题目与上下文质量较高；改进空间主要在类型细节与空值/空明细的稳健性
下一步：prompt-v2 加入 CAST、LEFT JOIN、按时间判过期、行范围按题面；跑第二轮观察 Q18 是否修正、
        以及是否出现“首轮对、二轮错”的回归
```

## 8. 证据清单与待补

```text
已归档
  round1/Q01—Q20.sql            模型原始 SQL（未经改写）
  round1/Q01—Q20.meta.json      题面、状态、tables/conditions/assumptions、usage、raw 原始响应
  round1/round1.json            模型、温度、max_tokens、thinking、prompt/context 哈希
  round1/checks.json            逐题执行结果、断言通过与否、SQL 哈希、用量
  本文件                        逐题判定、Q18 详析、人工修改记录
  ../week-14/v2-from-v1.md      v1 问题总结与 v2 规则映射
  reproducibility.md            四版十二次运行汇总（v1—v4 各 3 次）

校验结果
  prompt-v1 哈希与 round1.json 记录一致（5ee815ea…）
  schema-context 哈希一致（6d1e8107…）
  20 份 meta 均有 raw 原始响应，题面与 questions.json 一致

待补
  代表性截图（SSMS 结果网格，存于 screenshots/v1/，共 12 张，约 2.6 MB）
    L（2）  Q01-available-goods.png        7 行；Q10-low-stock.png        5 行
    M（2）  Q06-supplier-purchases.png     4 行；Q09-fund-by-reason.png    6 行
    H（8）  Q03-stock-ledger.png           5 行；Q05-returns.png           8 行
            Q12-latest-movement.png        8 行；Q16-net-revenue.png       7 行
            Q17-cumulative.png             9 行；Q18-moving-average.png   3 行（错误证据）
            Q19-member-net-spend.png       7 行；Q20-reconcile.png        10 行
    规则：v2 只截“修复项 + 新问题”，其余不截
    说明：截图为 1080 宽，状态栏库名和 SQL 首行右侧被窗口截断；标签页与结果内容足以对应题号
    核对：12 张的活动标签页文字与文件名一致（Q01—Q20）；Q16—Q18 另以 SQL 首行（sale_alloc / 日期聚合 / 三天序列）与结果列复核
  prompt-v2 的正式第二轮：待跑
```

