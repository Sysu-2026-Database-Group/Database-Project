# 第 15 周：销量数据集构造

本目录保存第 15 周的建表、特征生成和核对 SQL。合成数据写入独立实验库 `ShiguangBookstoreWeek15` 的 `week15` 模式，不向正常经营库写入，也不改变现有 Web 模型。

## 1. 文件

| 文件 | 作用 |
| --- | --- |
| `schema.sql` | 创建商品、销售、明细、退货、日历、库存快照、数据清单和每日特征表及约束 |
| `feature_dataset.sql` | 建立 `week15.usp_build_feature_dataset`，从日期骨架×商品范围生成一商品一天一行，并计算仅引用过去日期的滞后特征 |
| `check_feature_dataset.sql` | 在数据库中独立核对行数、唯一性、零值、汇总、源交易、库存和划分，有失败时抛出错误 |

配套脚本：

| 文件 | 作用 |
| --- | --- |
| `scripts/week15_generate_sales.py` | 用固定种子生成 90 天单据、退货和库存，写入数据库并调用特征过程 |
| `scripts/week15_export_dataset.py` | 导出完整、训练、测试 CSV，生成质量报告、数据清单和文件哈希 |
| `tests/test_week15_dataset.py` | 数据生成规则的无库测试及可选的 SQL Server 集成核对 |

## 2. 固定口径

| 项目 | 本版取值 |
| --- | --- |
| 数据集编号 | `week15-sales-v1` |
| 统计范围 | 2026-09-17 至 2026-12-15，连续 90 天 |
| 商品 | 6 个：4 个图书、2 个文创，均为固定商品范围 |
| 粒度 | `goods_id + sales_date` 唯一，一商品一天一行 |
| 随机种子 | `15152026` |
| 预测目标 | 下一日历日商品净售出件数；数量单位“件” |
| 毛销量 | 当天销售明细数量之和，同日多张销售单合并 |
| 退货量 | 当天已处理退货明细数量之和，通过原销售明细归到商品 |
| 净销量 | `gross_units - return_units` |
| 无交易日 | 毛销量和退货量均为 0，净销量补 0 |
| 训练集 | 2026-09-17 至 2026-11-15，60 个完整日期 |
| 测试集 | 2026-11-16 至 2026-12-15，30 个完整日期 |

销售单的 `已付/部分退款/已全退` 是当前状态。已经提交的销售在成交日计入毛销量，后续退货只在 `handled_at` 所在日扣减，不按当前状态回删原来的销售。因此退货不会改写较早日期的标签，历史数据可以按事件发生时点复算。同一天只有退货时净销量可以为负。

合成日历包含普通工作日、周末，以及 9 月 25 日中秋节和 10 月 1—7 日国庆节。该日历是本实验固定的合成营业日历，所有 `is_makeup_workday` 均为 0，不将其解释为完整法定调休表。商品需求由基础销量、周末效应、节假日效应、缓慢趋势和固定种子产生的波动组成。

库存保存期初、购入、销售扣减、退货入库、日末库存和缺货标记。`is_stockout` 表示实际售出少于未受库存限制的需求，不能仅由日末库存是否为 0 推断。库存守恒关系如下：

```text
closing_stock = opening_stock + stock_in + return_in - gross_out
```

## 3. 字段与时间关系

完整字段及取值见 [数据清单](../results/week-15/manifest.json)。其中三类容易混淆的字段按以下时间关系使用：

- `lag_1_net_units`：目标日期 D 的前一日净销量；每个商品首日为 `NULL`。
- `rolling_7_net_units`、`rolling_7_stockout_days`：D-7 至 D-1 日的汇总；不足 7 个历史日期时为 `NULL`。
- `closing_stock`、`is_stockout`：D 日结束后的核对字段，只能作为标签期信息审计，不能直接当作已知于 D 日之前的预测特征。

日历类型和节假日由历法预先确定。除上述审计字段外，脚本生成的滞后和滚动字段都只引用目标日之前的记录。

## 4. 复现

以下命令在本机可信连接、ODBC Driver 17/18 和已有 SQL Server 中执行。`--reset` 只清理名称含 `Week15` 的独立实验库内的 `week15` 数据。

```powershell
python scripts\week15_generate_sales.py --reset
python scripts\week15_export_dataset.py

sqlcmd -S localhost -E -C -d ShiguangBookstoreWeek15 `
  -f 65001 -i db\week-15\check_feature_dataset.sql -b -W -s "|"

$env:WEEK15_DSN = 'DRIVER={ODBC Driver 17 for SQL Server};SERVER=localhost;DATABASE=ShiguangBookstoreWeek15;Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=no;'
python -m unittest discover -s tests -p "test_week15_dataset.py" -v
```

换机器时可用 `--server`、`--database` 调整实例和实验库名，数据库名仍须包含 `Week15`；驱动可用 `--driver` 指定。实际生成与验收结果见 [第 15 周结果](../results/week-15/README.md)。
