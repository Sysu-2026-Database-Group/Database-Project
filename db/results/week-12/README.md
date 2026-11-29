# 第 12 周验收结果记录

- 日期：2026-11-29
- 数据库：本机 SQL Server，`localhost`，ODBC Driver 17
- 测试方式：运行器建立的 Week6 基线副本和 Week7 专用事务/身份副本
- 命令：`python -m scripts.project_runner test --config run.example.json --server localhost`
- 总体结果：**135 通过，失败 0、错误 0、跳过 0**
- 附加检查：测试状态恢复、临时登录清理、Week6 历史产物审计均 PASS

## 1. 递归查询

`db/recursive_query.sql` 使用临时层级树，并断言根节点、中间节点、叶节点和不存在编号的后代结果。SQL Server 实际运行通过（`W12-R01 recursion PASS`）。

| 根编号 | 存在 | 后代行数 | 结果摘要 |
|---:|---|---:|---|
| 1 | 是 | 5 | 2、3 为第 1 层；4、5 为第 2 层；6 为第 3 层 |
| 2 | 是 | 1 | 4，根相对层级 1 |
| 4 | 是 | 0 | 叶节点 |
| 999 | 否 | 0 | 不存在的根 |

递归路径含完整祖先 ID，限制层级并设置 `MAXRECURSION 100`。运行未向持久经营模型写入分类数据。

## 2. 销售与补货事务

两个 SQL 演示均在受限的收银员/库管身份下实际运行，仅经授权过程获取数据和执行业务写入；没有直接读写被禁止的业务表。

| 场景 | 验收结果 |
|---|---|
| 销售事务 | 通过 `api.usp_sale_quote` 预览，再调用 `api.usp_sale_create` 两次；隔离测试库核验只新增一单/一条请求，同请求重放不重复扣库存 |
| 补货收货 | 通过授权采购读取过程选取已审批且已付款单据，再调用 `api.usp_operation_write` 两次；测试确认库存/入库流水、采购状态、收货操作人/时间及幂等请求 |
| 中途失败 | 多商品收货在首项库存和流水已写入后注入失败；比较库存、采购、明细、库存流水、资金流水和请求记录快照，确认整体回滚 |
| 非法输入 | 非正数补货被数据库过程拒绝，不落采购单 |

销售入口 `api.usp_sale_create` 的既有行为保持兼容；`api.usp_sale_quote` 增加可选输出参数供 SQL 演示捕获报价，原有结果集仍保留。

## 3. 自动化回归与证据

递归 SQL、销售/补货脚本均接入全量集成测试。共 **135 项通过**，失败、错误、跳过均为 0。运行器报告的所有阶段通过，其中包含测试状态恢复、临时登录清理和 Week6 artifact audit。

```text
sql-results/recursive-query.log   递归查询实际 SQL 输出
sql-results/full-tests.log        135 项完整测试输出
sql-results/summary.json          本次运行摘要与阶段状态
```

完整复现命令：

```powershell
python -m scripts.project_runner test --config run.example.json --server localhost
```

## 4. 结论与边界

- 本周递归功能是课程演示查询，不改变现有“图书/文创”两类商品模型。
- 销售以数据库事务提交即完成；不新增与现有状态机重复的“完成销售”过程。
- 收货留痕字段由 `db/operations-entry.sql` 增量迁移，并在既有收货事务内更新；历史信息仅从关联购入流水回填，无法追溯时迁移失败，不猜测数据。
- 两个事务示例及回归使用隔离副本；未在经营库执行。浏览器视觉验收与跨电脑复验不在本轮范围内。
