# 第 14 周：自然语言转 SQL（输入与模板）

本目录是本周的**输入资产**：模式上下文、问题集、六版提示模板及其推导记录。运行结果、逐题判定和截图在 `db/results/week-14/`。

## 1. 文件清单

| 文件 | 作用 |
| --- | --- |
| `schema-context.json` | 模式上下文：21 表 / 158 字段 / 53 外键 / CHECK / 枚举 / 业务口径；由脚本从库导出 |
| `questions.json` | 20 题（Q01—Q20），含难度 L/M/H、覆盖点、预期核对锚点 |
| `prompt-v1.md` … `prompt-v6.md` | 六版提示模板；v6 为最终版本 |
| `v2-from-v1.md` | v1 问题总结 → v2 规则映射 |
| `v4-from-v2.md` | v2 的 Q16 证据 → v4 规则 10 |
| `v5-from-v4.md` | v4 的 Q14 证据 → v5 规则 11，以及规则 9/10 的措辞修订 |
| `v6-from-v5.md` | v5 的展示问题 → v6 规则 12/13 |
| `prompt-v2-changes.md`、`prompt-v3-changes.md` | v2 改动说明；v3 改动说明（v3 未采用） |

配套脚本：`scripts/week14_build_context.py`、`week14_check_context.py`、`week14_nl2sql.py`；测试：`tests/test_week14_schema_context.py`。

## 2. 版本演进

| 版本 | 新增规则 | 三次通过 | 结论 |
| --- | --- | --- | --- |
| v1 | 初版（只查、方言、JSON 契约） | 55/60 | Q18 稳定截断 |
| v2 | 8 整数聚合先 CAST；9 id 兜底排序 | 58/60 | Q18 修好；Q16 偶发 |
| v3 | 展示精度、列完整性（未采用） | 55/60 | 重写结构，引入回归 |
| v4 | 10 连接键与聚合粒度 | 59/60 | Q16 修好；Q14 偶发 |
| v5 | 规则 9/10 重写为“明细对齐→行净额→目标粒度汇总”；11 状态词 | 60/60 | 三条题同时稳定 |
| **v6** | 12 展示精度；13 列完整性（限定只改 SELECT 列表） | **60/60** | 正确性与展示同时达标，最终版 |

## 3. 复现命令

```powershell
# 1. 重新生成模式上下文（需要演示库）
.venv\Scripts\python.exe scripts\week14_build_context.py --database ShiguangBookstoreWeek7StockCheck20261121

# 2. 与库校验
.venv\Scripts\python.exe scripts\week14_check_context.py

# 3. 跑某一版（密钥在仓库根 .env，已被忽略）
.venv\Scripts\python.exe scripts\week14_nl2sql.py --prompt db\week-14\prompt-v6.md --round round6
```

上下文测试需要 `WEEK14_DSN`，未配置时自动跳过。

## 4. 环境与密钥配置

仓库根有两个文件：

```text
.env.example   模板，可提交；除占位符外没有任何真实凭据
.env           本地副本，已被 .gitignore 忽略（规则见第 22 行）
```

首次准备：

```text
.venv\Scripts\python.exe -c "import shutil; shutil.copy('.env.example','.env')"
```

然后用编辑器打开 `.env`，只填 `LLM_API_KEY` 一行，保存为 UTF-8（无 BOM）。

| 变量 | 必填 | 默认 | 说明 |
| --- | --- | --- | --- |
| `LLM_API_KEY` | 是 | 无 | DeepSeek API Key；缺失时脚本直接退出，不发送请求 |
| `LLM_BASE_URL` | 否 | `https://api.deepseek.com` | OpenAI 兼容地址 |
| `LLM_MODEL` | 否 | `deepseek-flash` | 模型名 |
| `LLM_TEMPERATURE` | 否 | `0` | 采样温度 |
| `LLM_MAX_TOKENS` | 否 | `1024` | 输出上限 |
| `LLM_TIMEOUT` | 否 | `60` | 单次请求超时（秒） |

读取顺序：进程环境变量优先，其次 `.env`；两者都没有则在发请求前退出。

安全约定：

```text
.env 不入库、不写进日志；run.json 只记录模型名、参数、prompt/context 哈希
密钥不写进模板、脚本、文档或截图；报错信息截断到 200 字符
换机器或换密钥时，只改本地 .env，不需要动仓库里的任何文件
```

`.env` 被误删时，重新执行上面的复制命令即可；`.env.example` 始终保持空密钥。

## 5. 相关目录

```text
docs/reports/report-week-14.md   v1 → v6 的完整结果文档
db/results/week-14/          每轮 SQL、逐题核对、分析、截图、可复现性汇总
scripts/week14_*.py          生成、校验、调用
tests/test_week14_schema_context.py
```
