# 拾光书店 · 数据库课程设计

一个以「单门店 + 线上预订自提」为背景的书店运营系统。

## 快速开始

前置：Windows；SQL Server（默认 `localhost\SQLEXPRESS`）；Python 3.12+；ODBC Driver 17/18；sqlcmd。

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
.\.venv\Scripts\pip install -r requirements.txt

Copy-Item run.example.json run.local.json   # 至少改 database / login_prefix；server、port 按需
.\run.ps1 setup                             # 首次建库，只跑一次
.\run.ps1 doctor                            # 6 项只读诊断
.\run.ps1 test                              # 完整回归，失败/错误/跳过均应为 0
.\run.ps1 start -Detach                     # 后台启动；不加 -Detach 则前台常驻，Ctrl+C 停止
.\run.ps1 verify -Http                      # 应 verify + verify-http 双 PASS
```

- 访问：`http://127.0.0.1:<port>`（默认 5000）；顾客端无需登录。
- 员工账号由 `setup` 生成，路径写在本机 `<settings_directory>/demo-credentials.local.json`（不提交）。
- 停止：`.\run.ps1 stop`；排障先看 `.runner/<最新运行>/summary.json` 与同目录 `*.log`。
- 若 PowerShell 禁止运行脚本，先执行 `Set-ExecutionPolicy -Scope Process Bypass`（只影响当前窗口）。

队友接手请先阅读 **[项目交接单](docs/team-handoff.md)**：包含换电脑运行、账号配置、完整验收证据、演示顺序及剩余交付事项。

第 16 周简单线性回归预测见[任务说明](docs/tasks/task-week-16.md)、[运行方法](db/week-16/README.md)和[预测结果与截图](db/results/week-16/README.md)。

第 17 周预测驱动的补货闭环见[任务说明](docs/tasks/task-week-17.md)、[数据库对象与复现](db/week-17/README.md)、[验收记录](db/results/week-17/README.md)与[阶段报告](docs/reports/report-week-17.md)；两类流程（自然语言转 SQL、预测驱动补货）的复现步骤分别见[第 14 周说明](db/week-14/README.md)与[第 17 周说明](db/week-17/README.md)。

### 第四阶段两类流程的统一复现

第四阶段有两条相互独立的入口，最后在“次日销量预测 → 补货建议 → 实际入库”处衔接。代码、数据库对象和证据路径如下：

```text
流程 A：自然语言转 SQL
db/week-14/schema-context.json ─┐
db/week-14/questions.json ──────┼─> scripts/week14_nl2sql.py
db/week-14/prompt-v1.md…v6.md ──┘          │
                                          ├─> db/results/week-14/round*/Q*.sql
                                          ├─> Q*.meta.json / checks.json
                                          └─> *-analysis.md / screenshots/

流程 B：销量数据集、线性回归与预测驱动补货
db/week-15/schema.sql + feature_dataset.sql
                 │ 由 scripts/week15_generate_sales.py 调用
                 ▼
week15.feature_dataset：6 商品 × 90 日 = 540 行
                 │
                 ├─> scripts/week15_export_dataset.py
                 │      └─> full/train/test CSV、manifest、质量检查
                 │
                 └─> db/week-16/schema.sql + scripts/train_predict.py
                        └─> week16.prediction_run / prediction_result
                            + db/results/week-16/<run_id>/
                                    │ 最新有效批次
                                    ▼
                 db/week-17/setup.sql + procedure.sql
                                    │
                                    ▼
                 api.usp_restock_from_prediction
                 -> dbo.goods / dbo.stock_movement / week17.restock_feedback
```

在仓库根目录执行以下步骤。示例使用 `localhost`；命名实例、数据库名和 ODBC 驱动按本机情况替换。

1. **自然语言转 SQL。** 准备至少含当前经营侧对象的实验库，并用现有 21 表结构生成上下文：

   ```powershell
   python -X utf8 scripts\week14_build_context.py `
     --server localhost --database ShiguangBookstoreWeek7StockCheck20261121 `
     --driver "ODBC Driver 17 for SQL Server"
   python -X utf8 scripts\week14_check_context.py `
     --server localhost --database ShiguangBookstoreWeek7StockCheck20261121 `
     --driver "ODBC Driver 17 for SQL Server"
   ```

   将 `.env.example` 复制为 `.env`，只在本地填写 `LLM_API_KEY`。先运行初版，再运行优化版；每版至少重复三次才能判断稳定性：

   ```powershell
   python -X utf8 scripts\week14_nl2sql.py --prompt db\week-14\prompt-v1.md --round round1
   python -X utf8 scripts\week14_nl2sql.py --prompt db\week-14\prompt-v2.md --round round2
   python -X utf8 scripts\week14_nl2sql.py --prompt db\week-14\prompt-v6.md --round round6
   ```

   每轮在 `db/results/week-14/<round>/` 查看 20 条 SQL、模型元数据和逐题断言；结果解释见[第 14 周结果报告](docs/reports/report-week-14.md)。模型返回内容不保证逐字节复现，因此应以每轮 `checks.json` 和三次重复结果为准。

2. **生成并导出销量数据集。** `--reset` 只操作名称符合第 15 周约束的独立实验库；不要把它指向经营库：

   ```powershell
   python -X utf8 scripts\week15_generate_sales.py --server localhost --reset
   python -X utf8 scripts\week15_export_dataset.py --server localhost
   ```

   前者生成合成订单、退货、库存与 `week15.feature_dataset`；后者导出 `db/results/week-15/` 下的完整集、训练集、测试集、清单和 SHA-256。训练口径为前 60 天、测试口径为后 30 天，不随机打乱。

3. **安装预测依赖并训练。** 第 16 周脚本固定连接 `localhost` 的 `ShiguangBookstoreWeek15`：

   ```powershell
   .venv\Scripts\python.exe -m pip install -r db\week-16\requirements.txt
   sqlcmd -S localhost -E -C -d ShiguangBookstoreWeek15 -b -f 65001 -i db\week-16\schema.sql
   .venv\Scripts\python.exe -X utf8 scripts\train_predict.py
   sqlcmd -S localhost -E -C -d ShiguangBookstoreWeek15 -b -f 65001 -i db\week-16\check_prediction.sql -W -s "|"
   ```

   脚本按商品进行回测、重新拟合并把运行信息和 6 条次日建议写回 `week16`；输入、测试明细、MAE 和数据库回查结果写入新批次目录。训练与测试说明见 [第 16 周 README](db/week-16/README.md)。

4. **验证预测驱动的补货闭环。** 第 17 周不能直接改写常驻预测库，应让准备脚本创建同时含 Week7 经营对象与 Week15/16 数据的一次性验收副本：

   ```powershell
   python -X utf8 scripts\week17_prepare_verify_db.py prepare `
     --server localhost --database ShiguangBookstoreWeek7Week15Verify20261227 --recreate
   $env:WEEK17_TEST_ADMIN_DSN = 'DRIVER={ODBC Driver 17 for SQL Server};SERVER=localhost;DATABASE=ShiguangBookstoreWeek7Week15Verify20261227;Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=no;'
   python -X utf8 -m unittest discover -s tests -p "test_week17_restock.py" -v
   python -X utf8 scripts\week17_prepare_verify_db.py accept `
     --server localhost --database ShiguangBookstoreWeek7Week15Verify20261227
   sqlcmd -S localhost -E -C -b -f 65001 `
     -d ShiguangBookstoreWeek7Week15Verify20261227 `
     -v DatabaseName=ShiguangBookstoreWeek7Week15Verify20261227 `
     -i db\week-17\check_restock.sql -W -s "|"
   ```

   准备脚本会生成商品 105 建议补货 9 件、其余 5 个商品建议量为 0 的样例批次，并加入失败、错日、缺行和旧批次作为选批负例。验收后使用同一脚本的 `cleanup` 子命令删除临时库。完整口径及清理方法见 [第 17 周 README](db/week-17/README.md)。

当前表结构见 [Web v1.0 数据字典](docs/specs/spec-data-dictionary-web-v1.0.md)与 [ER 图](ER/er-diagram-web-v1.0.drawio)。第 15 周销量数据集见 [任务说明](docs/tasks/task-week-15.md)、[构造与复现](db/week-15/README.md)和[数据验收](db/results/week-15/README.md)。历周提交及验收见 [课程成果归档](docs/archive/README.md)。

当前应用已提供顾客预订/取消/会员自助、收银销售/取货/会员/退款、库管商品/采购/收货/报损/退货回收及店长经营管理。准备、启动和验收统一使用根目录 [`run.ps1`](run.ps1)：`setup` → `doctor` → `test` → `start -Detach` → `verify -Http`，结束时 `stop`。日常操作见[全角色手册](docs/design/web-operation-manual.md)。

第 7—9 周 Web 的设计、实现、测试与截图见[Web 实验报告](docs/reports/report-web-v1.0.md)，正文截图在 `docs/reports/assets/web-v1.0/`，运行证据在[本轮复验记录](db/results/week-7/stage-report-20261107/README.md)；第 5—6 周设计与迁移见[第六周报告](docs/reports/report-week-6.md)与[设计说明](docs/design/design-notes-v1.0.md)。跨机复现已有用户确认，执行信息和原始输出待补。第二阶段的个人签收见[分工表 v1.0](docs/reports/team-division-v1.0.md)，第三阶段（第 10—13 周）的分工与签收见[分工表 v2.0](docs/reports/team-division-v2.0.md)。

项目目标不是做出一个网站，而是把「钱、书、人」在时间轴上的流动，
落成 SQL Server 上一套**可审查、可对账、可回滚**的表、约束与事务。

---

## 一、项目成员

| 角色 | 姓名 |
|---|---|
| 队长 | 林泽群 |
| 队员 | 黄智亮 |
| 队员 | 梁宇聪 |

这是一个为期 3 个月的数据库课程设计项目，由 3 人小组完成，分 3 个阶段推进。

---

## 二、仓库结构

```text
Database-Project/
├─ README.md       项目速览（本文件）
├─ docs/           正式文档 —— 已被敲定的设计口径
├─ drafts/         草稿 —— 讨论稿与中间产物（敲定后才迁入 docs/）
├─ ER/             第 5 周 ER 图（可编辑源文件 + 清晰导出图 + 审查记录）
├─ homework/       课程官方材料 —— 每周底线任务
├─ app/            Web 应用：顾客/收银/库管/店长全流程与受限过程调用
├─ tests/          应用、真实 SQL Server 权限、销售事务及并发测试
└─ db/             Week 3–4 基线、Week 6 迁移、Week 10–13 对象与并发实验、复现与执行记录
```

目录职责、命名规范与协作约定见
[`docs/project-conventions.md`](docs/project-conventions.md)。

---

## 三、课程项目概览

### 3.1 项目背景

「拾光书店」是一家**单门店**书店，营业面积约 120 ㎡。
除线下零售外，它还开放**线上预订并到店自提** —— 这正是本项目最核心的设计难点：
线上与线下共享同一批库存，必须有一套能说清「谁先占了货」的模型。

| 项 | 内容 |
|---|---|
| 门店形态 | 单门店 + 线上预订自提，无物流 |
| 商品范围 | 新书（文学 / 社科 / 计算机 / 教辅）+ 文创周边；无二手书、无规格变体 |
| 员工 | 共 4 人，分为 3 类岗位：店长 1 人、收银员 2 人、库管 1 人（**不设系统管理员**） |
| 上下游主体 | 上游供应商提供商品与报价；下游顾客选购、预订、取货、退货；两者均非店内岗位 |
| 会员体系 | 购买会员卡入会（卡一年有效）；**分银卡 / 金卡两档**；不做储值 |
| 资金口径 | 收付实现制；**店内资金总额**与**经营盈亏**分列两个指标 |

> **用词说明**：「**库管**」与 `docs/specs/spec-roles.md` 中的「**库存管理员**」**指同一岗位** ——
> 角色文档用后者，数据字典里的岗位枚举用前者；不是两个岗位。

> **业务流程在哪**：15 条业务的「**一串动作（谁做什么）**」见 `docs/specs/spec-businesses.md` §1
> （按**货线（库存管理员）· 钱与顾客线（收银员）· 决策线（店长）**分组）；
> 角色能做什么 / 不能做什么见 `docs/specs/spec-roles.md`。
> 本文**只作索引、不复述** —— 业务口径与理由一律以 `docs/` 为准（单一出处）。

### 3.2 项目目标

本项目是一次**数据库设计练习**，不是 Web 工程练习。做得好不好，只看两条：

1. **数据建模是否规范** —— ER 是否正确、范式判断及保留冗余的理由是否成立、约束是否完整。
2. **数据流动是否可解释** —— 每个业务动作引起的表级变化，能否说清、查到、回滚。

由此推出一条贯穿全项目的原则：**应用层刻意做薄**，
业务规则尽量下沉到数据库（约束 / 触发器 / 存储过程），
数据库是主角，应用只是它的遥控器。

### 3.3 设计要点

- **数据库是主角，应用只是遥控器** —— 业务规则尽量下沉为约束、触发器与存储过程；
  应用按第7—9周要求分为页面、业务、数据访问层；仅数据访问层连接 SQL Server，采用参数绑定和后端权限检查。已提供顾客、收银、库管、店长四类角色的完整流程（B1—B15），含预订取货、退货回收、采购闭环、会员办理与经营报表；实现说明见 [应用使用说明](app/README.md)。
- **单据驱动** —— 采购申请单、销售单、预订单、退货单都采用「头 + 明细」两级结构，
  明细行逐条留痕、可回溯；**每张单据都有单号**，卖货与预订的单据会交给顾客一份。
- **库存只维护计数** —— 保留「在架总量」与「已订量」两个计数，
  可售量由二者**派生**而不单独存列，减少独立存储列；两项计数与明细的跨表一致性仍需事务入口维护和主动对账。
- **线上预订只锁货** —— 预订单不含任何金额字段，价格与折扣等到到店结算时才确定；
  预订阶段不动钱、不动积分。
- **资金逐笔留痕** —— 每笔资金变动都记录金额、原因、时间与**变动前后余额**，
  账面可以随时复查。

### 3.4 技术选型

| 层 | 选型 | 说明 |
|---|---|---|
| 数据库引擎 | SQL Server Express | 主战场（**版本以本地为准** —— 不同机器可能是 2022 / 2025 等；本 README 不写死版本，脚本只用通用 T-SQL） |
| 数据库工具 | SSMS | 建库、调试、执行计划 |
| 应用层 | Python 3 + Flask | 刻意保持薄，无 ORM 抽象 |
| 数据库驱动 | pyodbc + ODBC Driver 18 | 直接执行 T-SQL |
| 模板引擎 | Jinja2 | 服务端渲染，页面简单 |
| 前端样式 | 单文件 CSS，无构建工具 | 简洁优先 |

小组对 C/C++ 最熟，Web 层不是学习目标。Flask 代码量最小，每条 SQL 都直接可见，
最贴合「学 SQL」的诉求。

---

## 四、文档导航

> **怎么找**：先看 `specs/`（口径）、`web-operation-manual.md`（怎么用）、`team-handoff.md`（怎么接手）、`task-web-development.md`（做到哪）；历史周报与验收证据在本节后半与 `db/results/`，只在追溯时读。

| 文档 | 内容 | 状态 |
|---|---|---|
| `docs/specs/spec-scenario.md` | 场景说明：拾光书店 | ✅ 已敲定 |
| `docs/specs/spec-roles.md` | 角色与职能清单 | ✅ 已敲定 |
| `docs/specs/spec-businesses.md` | 业务清单与**业务流程**（15 条动作链）+ R 系列规定 | ✅ 已敲定 |
| `docs/specs/spec-data-boundary.md` | 数据边界清单：什么进库 / 什么不进库（逐条给理由） | ✅ 已敲定 |
| `docs/specs/spec-data-dictionary.md` | 数据字典：19 张基表的字段、域、码与样例元组；Web 增量实体见 `docs/design/web-model-extension.md` | 设计口径 |
| `docs/tasks/task-week-N.md` | 第 N 周任务说明：官方原文、本组任务说明与验收标准 | 第 1—6 周、[第 10 周](docs/tasks/task-week-10.md)、[第 11 周](docs/tasks/task-week-11.md)、[第 12 周](docs/tasks/task-week-12.md)、[第 13 周](docs/tasks/task-week-13.md)、[第 14 周](docs/tasks/task-week-14.md)、[第 15 周](docs/tasks/task-week-15.md)、[第 16 周](docs/tasks/task-week-16.md)、[第 17 周](docs/tasks/task-week-17.md) |
| [第 10 周交付与验收](db/results/week-10/README.md) | 存储过程、函数、调用试验及审核复验 | 隔离副本技术验证通过 |
| `docs/tasks/task-v0.1.md` | 第一阶段作业（可运行的数据库原型 v0.1）任务说明与验收标准 | 当前口径 |
| `docs/reports/report-v0.1.md` | v0.1 阶段总结：场景、边界、表设计、约束权限、过程与问题修正 | ✅ 已整理 |
| [`docs/reviews/review-week-1.md`](docs/reviews/review-week-1.md) – [`docs/reviews/review-week-4.md`](docs/reviews/review-week-4.md) | 第一至第四周组内验收记录 | ✅ 已整理 |
| `docs/reports/team-division-v0.1.md` | v0.1 组内分工与复核责任 | ✅ 已整理 |
| `docs/reports/evidence-v0.1.md` | v0.1 八类验收证据索引（脚本、文本结果、SSMS 截图及对应语句） | ✅ 八类齐备（2026-10-06） |
| `docs/design/er-mapping-v1.0.md` | **业务规则与映射清单**：19 张表逐张审查的结论 + ER 图图例 | ✅ Week 5 定稿（2026-10-11） |
| `docs/design/design-notes-v1.0.md` | **ER 设计说明与验证记录**：设计思路 · 三组对照 · 实例验证 | ✅ Week 5 定稿（2026-10-11） |
| `docs/design/issues-v0.1.md` | **v0.1 问题清单**：现象 / 业务证据 / 影响 / 方向 + 三种结论 | ✅ Week 5 定稿（2026-10-11） |
| [`ER/er-diagram-v1.0.drawio`](ER/er-diagram-v1.0.drawio) · [`ER/er-diagram-v1.0.png`](ER/er-diagram-v1.0.png) | **ER 图**：可编辑源文件 + 清晰导出图（审查记录 `ER/review-v1.0.md`） | ✅ Week 5 定稿（2026-10-11） |
| [AI 使用记录](docs/ai-usage-log.md) | 按周记录 AI 协助、人工决定及验证 | 已更新至第 13 周 |
| [`docs/design/design-normalization-v1.0.md`](docs/design/design-normalization-v1.0.md) | 19 表依赖与范式、四表冗余取舍、迁移设计 | 2026-10-21 Agent 复核修订 |
| [`docs/reviews/review-week-6.md`](docs/reviews/review-week-6.md) | Week 6 逐项验收与原始证据入口 | 允许AI自检；本轮45步与规则补测通过，ER人工验收已于2026-10-22由梁宇聪确认通过 |
| [`docs/reports/report-week-6.md`](docs/reports/report-week-6.md) | 第六周报告素材：思路、过程、结论与限制 | 已同步本轮验收 |
| [`docs/reports/report-v2.0.md`](docs/reports/report-v2.0.md) | **第三阶段实验报告**：复现说明（对象职责、脚本顺序、测试数据、两项事务、双会话步骤）、设计思路、对象与查询、并发实验、总结 | 技术验收完成（138 项通过） |
| [`docs/reports/team-division-v2.0.md`](docs/reports/team-division-v2.0.md) | 第三阶段组内分工与签收：按周负责、其余人 review | 待签收 0/3 |
| `docs/project-conventions.md` | 项目规范：物料结构、目录职责、命名与协作约定 | ✅ |
| `db/README.md` 及脚本 | Week 3–4 基线与 Week 6 迁移、回归和验收说明（结果与记录见 `db/results/`） | ✅ 已由非作者组员在本机独立复现（2026-10-05，记录见 `db/results/week-4/week-4.md`） |

**文档不再用编号** —— `docs/` 下一律「前缀 + 名字」，前缀如 `task-` / `plan-` / `dev-` / `debug-` 等。
`drafts/` 仅保留几份历史周计划与草稿索引（`plan-week-*.md` / `README.md`），用于追溯旧方案；当前业务、编号和表结构以 `docs/specs/spec-*.md` 为准。课程原件及各周 Markdown 转写（第一至六周）在 `homework/`。

本轮的**复现证据**（SQLCMD 九步的原始输出 `db/results/week-4/week-4-verify2-*.txt`）与**结果证据**（八类 SSMS 截图 **13 张**
`db/results/week-4/week-4-verify2-ssms-<类别>.png`，另有 4 张总览 / 对账图）都在 `db/results/`；
**每张截图对应的 SQL 语句与预期值**集中记在 `docs/reports/evidence-v0.1.md` **§3**，
结论与核对方式见 `db/results/week-4/week-4.md` 与 `db/README.md` §7。

课程原件对照与提交材料索引见 [docs/README.md](docs/README.md)。第7—9周应用已覆盖四类角色的完整流程；独立服务连接与六类运行身份已配置，真实 SQL 权限通过隔离库身份切换测试验证。第二周独立严格样例文件的旧引用缺失，已在该周验收记录标明待核实。

第 5—6 周历史 ER 为 [v1.4 用户调整修订图](ER/er-diagram-v1.4.drawio) 与[PNG](ER/er-diagram-v1.4.drawio.png)。保持原整体布局和19实体尺寸，仅微调4框对齐，修正文义、属性和局部连线；见[逐表审查与检查](ER/review-v1.4.md)。此前v1.4/v1.5重排稿已撤下，当前v1.4沿用用户调整的布局，人工验收已于2026-10-22由梁宇聪确认通过。当前 Web 版另有[21 实体 ER 图源](ER/er-diagram-web-v1.0.drawio)与[PNG](ER/er-diagram-web-v1.0.png)。

第六周验收口径已统一为允许AI自检，人工验收确认及当前技术证据见[正式验收记录](docs/reviews/review-week-6.md)。
