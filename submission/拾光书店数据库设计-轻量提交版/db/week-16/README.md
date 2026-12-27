# 第 16 周 · 按商品预测次日销量

[任务与设计](../../docs/tasks/task-week-16.md) · [运行记录、截图及分析](../results/week-16/README.md)

## 复现步骤

在仓库根目录用 PowerShell 执行。本次使用 Python 3.14.2、本地 SQL Server 默认实例、Windows 可信连接。需要 ODBC Driver 17 或 18 及实验库建表和读写权限。脚本固定访问 localhost 的 ShiguangBookstoreWeek15。

沿用项目的 pyodbc，另用 scikit-learn 1.10.0 提供普通最小二乘回归。周次依赖单独列出，Web 应用无需安装科学计算包。手写最小二乘需要额外处理共线性和数值稳定性。更换库版本或平台后需复核浮点误差和进位边界。

```powershell
uv pip install --python .venv/Scripts/python.exe -r db/week-16/requirements.txt
# 仅当第 15 周实验库尚未准备时执行下一行。已有数据无需重建。
.venv/Scripts/python.exe -X utf8 scripts/week15_generate_sales.py
```

准备好数据库后执行以下命令。建表脚本可重复执行。旧版实验库也需先重跑 schema.sql，以补建 `week16.prediction_calendar` 并写入 2026-12-16 的合成日历记录。预测脚本每次新增一批，标准输出给出编号和证据目录。

```powershell
sqlcmd -S localhost -E -C -d ShiguangBookstoreWeek15 -b -f 65001 -i db/week-16/schema.sql
.venv/Scripts/python.exe -X utf8 scripts/train_predict.py
.venv/Scripts/python.exe -X utf8 -m unittest discover -s tests -p test_week16_prediction.py -v
sqlcmd -S localhost -E -C -d ShiguangBookstoreWeek15 -b -f 65001 -i db/week-16/check_prediction.sql -W -s "|"
```

可选的回滚实验会产生一条有意保留的 FAILED 记录。第一条结果插入后触发异常，预期退出码为 1。随后重新执行正常预测及核验命令，确认失败批次为 0 行、成功批次各 6 行。核验脚本默认展示最近成功批次，在 SSMS 中修改开头的 `@run_id` 可查指定成功批次。末尾的 demo_only 行用只读常量演示库存不足时的补货计算，不写入业务表。

```powershell
.venv/Scripts/python.exe -X utf8 scripts/train_predict.py --simulate-failure
```

## 数据与事务

- 从特征表读取 540 行，复用第 15 周的 18 项源数据检查。按 UTF-8、LF 导出后核对第 15 周清单中的 SHA-256，防止同一版本的数据发生漂移。只用归档清单校验版本，训练输入来自 SQL Server。
- 每商品的前 7 天用于准备窗口。09-24 至 11-15 拟合，11-16 至 12-15 测试，之后用 09-24 至 12-15 重新拟合。输入为周末、节假日、昨日净销量、前 7 日净销量均值。预测日由固定数据版本的末日加 1 得出。脚本按日期从预测日日历读取两个标记，在 input.json 中保存来源和值。缺行时记录 FAILED 和日期，不生成商品结果。
- `week16.prediction_run` 单独记录启动及输入摘要。结果插入和 SUCCESS 同事务提交，表约束核对计算。异常回滚后另记 FAILED。时间戳为 UTC。连接中断或进程被强制终止可能留下 RUNNING，不能作为有效批次。退出码 2 表示连接、状态更新或文件导出异常，先核查库内状态和本地 errors.local.log。
- 每批目录包含输入快照、摘要、逐日测试和 MAE，以及数据库回查 CSV。失败批次仅保留已生成的材料。跨库编号重合时目录名追加启动时间。本周不执行入库或修改库存。
