# 第 13 周双会话实验重放

## 自动验收

在仓库根目录执行。命令中的实例名按本机环境填写。

```powershell
python -m scripts.project_runner test --config run.example.json --server localhost
```

运行器在新建的身份测试副本上执行下列 A/B 实验，并将会话编号、步骤、DMV 锁等待证据和断言结果保存到 `.runner/test-*/**-week13-dual-session.log`。销售测试副本随后用受限业务账号验证真实的销售和采购收货入口。完整测试日志位于同次运行的 `*-full-tests.log`。

### 单独重放 RCSI 开启轮

在仓库根目录用项目 Python 环境执行以下命令，按本机环境填写实例名和已安装的 ODBC 驱动。命令新建空实验库，在 A、B 连接前开启 RCSI。启用时目标库须无其他连接，空库无需切换到单用户模式。见 [Microsoft Learn 的隔离级别说明](https://learn.microsoft.com/zh-cn/sql/t-sql/statements/set-transaction-isolation-level-transact-sql?view=sql-server-ver17)。

```powershell
$env:WEEK13_SERVER = 'localhost'
$env:WEEK13_DRIVER = 'ODBC Driver 17 for SQL Server'
$env:WEEK13_DATABASE = 'ShiguangBookstoreWeek13LabRcsi' + [guid]::NewGuid().ToString('N').Substring(0,8)
sqlcmd -S $env:WEEK13_SERVER -d master -E -C -b -Q "CREATE DATABASE [$env:WEEK13_DATABASE];"
if ($LASTEXITCODE -ne 0) { throw '创建实验库失败' }
sqlcmd -S $env:WEEK13_SERVER -d master -E -C -b -Q "ALTER DATABASE [$env:WEEK13_DATABASE] SET READ_COMMITTED_SNAPSHOT ON;"
if ($LASTEXITCODE -ne 0) { throw '开启 RCSI 失败' }
python -c "import os; from app.local_config import connection_string; from scripts.week13_experiments import replay; replay(connection_string(os.environ['WEEK13_SERVER'], os.environ['WEEK13_DATABASE'], os.environ['WEEK13_DRIVER']))"
if ($LASTEXITCODE -ne 0) { throw 'RCSI 开启轮重放失败' }
```

通过时，A 和 B 的会话首行记录中 RCSI 都为 `True`，`B1_COMMITTED` 在 A 回滚前读到 10，`B1_LOCKING` 则等待 A，末尾输出 `Week 13 dual-session experiments PASS`。重放会清理实验表并保留空实验库。见 [RCSI 开启轮原始输出](../results/week-13/dual-session-rcsi-on.log)。

## 在 SSMS 中逐步复现

1. 创建一个专用测试数据库，名称以 `ShiguangBookstoreWeek13Lab` 开头。在 A、B 两个窗口连接同一测试库，各执行 [session.sql](session.sql)，确认 SPID 不同并记录隔离级别、RCSI 与 SQL Server 版本。在 A 执行一次 [setup.sql](setup.sql)。
2. 每轮开始前确认 A、B 的 `@@TRANCOUNT` 都是 0，然后在空闲窗口执行 [reset.sql](reset.sql)。简化库存表的 P、Q 分别对应项目商品库存，单据表的 S、R 分别代表销售完成、补货完成。
3. 只选中表中当前 `-- STEP` 到下一标签之间的语句执行。在一个窗口发出会等待的步骤后，切换窗口继续。可以用第三个观察窗口执行 [observe.sql](observe.sql)，取消首条 `DECLARE` 的注释并填入 A、B 的会话编号。发出解锁步骤前观察锁模式、状态及阻塞关系。观察查询需要具备相应的 SQL Server DMV 权限。

| 实验 | A / B 脚本 | 执行顺序 |
| --- | --- | --- |
| 写入等待 | [A](write-wait-a.sql) / [B](write-wait-b.sql) | `A1 → B1 等待 → A2_COMMIT → B1 完成`，P=13，S=1、R=1。重置后改用 `A2_ROLLBACK`，P=15，S=0、R=1。 |
| 脏读对照 | [A](dirty-read-a.sql) / [B](dirty-read-b.sql) | `A1 → B1_DIRTY 读到 15 → A2`，随后 P=10。重置后 `A1 → B1_COMMITTED → A2`。RCSI 关闭时 B 等待后读 10，开启时 B 直接读 10。开启时可再重置，用 `B1_LOCKING` 观察锁等待。 |
| 不可重复读对照 | [A](repeatable-read-a.sql) / [B](repeatable-read-b.sql) | `A1_COMMITTED 读到 10 → B1 完成 → A2 读到 15`。重置后 `A1_REPEATABLE 读到 10 → B1 等待 → A2 再读 10 并提交 → B1 完成`。 |
| 死锁与改进 | [A](deadlock-a.sql) / [B](deadlock-b.sql) | `A1 → B1_REVERSE → A2 等待 → B2_REVERSE`。B 为指定的低优先级会话，捕获 1205 后检查是否仍需回滚，确认事务计数为 0。A 完成后 P=8、Q=7，S=1、R=0。重置后 `A1 → B1_ORDERED 等待 → A2 完成 → B1_ORDERED 完成`，P=13、Q=12，S=1、R=1。 |

可在两个会话都空闲时用 `SELECT * FROM dbo.week13_stock; SELECT * FROM dbo.week13_document;` 核对结果。脚本的锁等待超时为 15 秒，人工采集证据时可以在两个专用实验会话中延长等待时间。

实验结束后，A、B 各执行 [session-cleanup.sql](session-cleanup.sql)，确认开放事务为 0，再在空闲窗口执行 [cleanup.sql](cleanup.sql) 删除本次实验表。

## 真实订单及收货回归

`SaleDatabaseTests` 调用现有受限账号的销售确认与采购收货入口。两张单都以 Q、P 的顺序传入明细，核对最终流水按 P、Q 写入。专用测试触发器暂停已写入首条销售库存流水的事务，观察收货事务确实在商品锁上等待，再分别放行销售提交或注入错误触发回滚。收货成功后重放同一请求，核对单据、库存与流水。

另一项回归让两个独立销售请求各买 6 件并竞争同一商品的 10 件库存。验收核对只生成一张销售单、一条扣减流水及一个完成请求，失败请求返回库存不足。现有第 12 周销售与收货的提交、回滚和幂等用例随完整测试一同运行。
