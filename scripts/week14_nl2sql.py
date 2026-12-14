"""第 14 周 NL2SQL：把自然语言问题提交给模型，保存生成的 SQL。

只负责“生成 + 解析 + 落盘”，不执行 SQL。执行与判定由人工在测试库完成。

用法：
    .venv\\Scripts\\python.exe scripts\\week14_nl2sql.py --only Q01
    .venv\\Scripts\\python.exe scripts\\week14_nl2sql.py --round round1

配置来源：环境变量优先，其次仓库根目录 .env（已被 .gitignore 忽略）。
缺少 LLM_API_KEY 时直接退出，不发送任何请求。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PROMPT = ROOT / 'db' / 'week-14' / 'prompt-v1.md'
DEFAULT_SCHEMA = ROOT / 'db' / 'week-14' / 'schema-context.json'
DEFAULT_QUESTIONS = ROOT / 'db' / 'week-14' / 'questions.json'
PLACEHOLDER = '{{SCHEMA_CONTEXT}}'

FORBIDDEN = re.compile(
    r'\b(INSERT|UPDATE|DELETE|MERGE|EXEC|EXECUTE|CREATE|ALTER|DROP|TRUNCATE|'
    r'BACKUP|RESTORE|DBCC|USE|GRANT|REVOKE|DENY|OPENROWSET|OPENQUERY|xp_\w+)\b',
    re.IGNORECASE)
SELECT_INTO = re.compile(r'\bINTO\b', re.IGNORECASE)
FENCE = re.compile(r'^\s*```(?:json)?\s*|\s*```\s*$')


def load_env(path: Path) -> dict:
    """读 .env，但不覆盖已存在的环境变量。"""
    values = dict(os.environ)
    if path.exists():
        for line in path.read_text(encoding='utf-8').splitlines():
            line = line.strip()
            if not line or line.startswith('#') or '=' not in line:
                continue
            key, value = line.split('=', 1)
            values.setdefault(key.strip(), value.strip())
    return values


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def strip_leading_comments(sql: str) -> str:
    text = sql.lstrip()
    while True:
        if text.startswith('--'):
            newline = text.find('\n')
            if newline == -1:
                return ''
            text = text[newline + 1:].lstrip()
        elif text.startswith('/*'):
            end = text.find('*/')
            if end == -1:
                return ''
            text = text[end + 2:].lstrip()
        else:
            return text


def check_sql(sql: str) -> str | None:
    """返回问题描述；None 表示通过白名单。"""
    if not isinstance(sql, str) or not sql.strip():
        return 'sql 为空'
    body = strip_leading_comments(sql)
    if not re.match(r'(?is)^(SELECT|WITH)\b', body):
        return '首关键字不是 SELECT/WITH'
    if FORBIDDEN.search(body):
        return '包含被禁止的语句或关键字'
    if SELECT_INTO.search(body):
        return '包含 SELECT ... INTO'
    stripped = body.rstrip().rstrip(';')
    if ';' in stripped:
        return '包含多条语句'
    return None


def call_model(env: dict, system: str, question: str, args) -> tuple[dict, dict]:
    url = env['LLM_BASE_URL'].rstrip('/') + '/chat/completions'
    payload = {
        'model': env['LLM_MODEL'],
        'messages': [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': question},
        ],
        'temperature': float(env.get('LLM_TEMPERATURE', '0')),
        'max_tokens': int(env.get('LLM_MAX_TOKENS', '1024')),
        'stream': False,
        'response_format': {'type': 'json_object'},
        'thinking': {'type': 'disabled'},
    }
    request = urllib.request.Request(
        url, data=json.dumps(payload, ensure_ascii=False).encode('utf-8'),
        headers={'Authorization': 'Bearer ' + env['LLM_API_KEY'],
                 'Content-Type': 'application/json'})
    timeout = float(env.get('LLM_TIMEOUT', '60'))
    last_error = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode('utf-8')), payload
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode('utf-8', errors='replace')[:200]
            last_error = f'HTTP {exc.code}: {detail}'
            if exc.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(last_error) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            last_error = f'网络错误: {exc}'
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
                continue
            raise RuntimeError(last_error) from exc
    raise RuntimeError(last_error or '未知调用错误')


def parse_reply(content: str) -> dict:
    text = FENCE.sub('', content.strip())
    return json.loads(text)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='第 14 周 NL2SQL 生成脚本')
    parser.add_argument('--round', default='round1', help='输出目录名，默认 round1')
    parser.add_argument('--prompt', default=str(DEFAULT_PROMPT))
    parser.add_argument('--schema', default=str(DEFAULT_SCHEMA))
    parser.add_argument('--questions', default=str(DEFAULT_QUESTIONS))
    parser.add_argument('--out', default=None, help='默认 db/results/week-14/<round>')
    parser.add_argument('--only', default=None, help='只跑指定题号，逗号分隔，如 Q01,Q07')
    parser.add_argument('--env-file', default=str(ROOT / '.env'))
    args = parser.parse_args(argv)

    env = load_env(Path(args.env_file))
    missing = [key for key in ('LLM_API_KEY', 'LLM_BASE_URL', 'LLM_MODEL') if not env.get(key)]
    if missing:
        print(f'缺少配置：{", ".join(missing)}（检查环境变量或 .env）', file=sys.stderr)
        return 2

    template = Path(args.prompt).read_text(encoding='utf-8')
    if template.count(PLACEHOLDER) != 1:
        print(f'模板里的 {PLACEHOLDER} 必须恰好出现一次，实际 {template.count(PLACEHOLDER)} 次', file=sys.stderr)
        return 2
    schema_text = Path(args.schema).read_text(encoding='utf-8')
    system = template.replace(PLACEHOLDER, schema_text)

    questions = json.loads(Path(args.questions).read_text(encoding='utf-8'))['questions']
    if args.only:
        wanted = {item.strip().upper() for item in args.only.split(',') if item.strip()}
        questions = [q for q in questions if q['id'].upper() in wanted]
        if not questions:
            print('没有匹配的题号', file=sys.stderr)
            return 2

    out_dir = Path(args.out) if args.out else ROOT / 'db' / 'results' / 'week-14' / args.round
    out_dir.mkdir(parents=True, exist_ok=True)

    run_meta = {
        'round': args.round,
        'started_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'model': env['LLM_MODEL'],
        'base_url': env['LLM_BASE_URL'],
        'temperature': float(env.get('LLM_TEMPERATURE', '0')),
        'max_tokens': int(env.get('LLM_MAX_TOKENS', '1024')),
        'thinking': 'disabled',
        'response_format': 'json_object',
        'prompt_file': str(Path(args.prompt).relative_to(ROOT)) if Path(args.prompt).is_absolute() else args.prompt,
        'prompt_sha256': sha256_text(template),
        'context_sha256': sha256_text(schema_text),
        'results': [],
    }

    problems = 0
    for question in questions:
        qid = question['id']
        user = f"{qid}：{question['question']}"
        started = time.time()
        record = {'id': qid, 'question': question['question'], 'status': '', 'elapsed_ms': 0}
        sql = ''
        try:
            reply, payload = call_model(env, system, user, args)
            elapsed = int((time.time() - started) * 1000)
            content = (reply['choices'][0]['message'].get('content') or '').strip()
            usage = reply.get('usage') or {}
            record.update({
                'elapsed_ms': elapsed,
                'usage': {k: usage.get(k) for k in ('prompt_tokens', 'completion_tokens', 'total_tokens')},
                'response_model': reply.get('model'),
                'raw': content,
            })
            parsed = parse_reply(content)
            sql = parsed.get('sql') or ''
            record['tables'] = parsed.get('tables')
            record['conditions'] = parsed.get('conditions')
            record['assumptions'] = parsed.get('assumptions')
            if not sql:
                record['status'] = 'refused'
                record['error'] = parsed.get('error') or '模型未给出 sql'
            else:
                violation = check_sql(sql)
                record['status'] = 'ok' if violation is None else 'rejected'
                if violation:
                    record['error'] = violation
        except json.JSONDecodeError as exc:
            record['status'] = 'invalid_json'
            record['error'] = f'JSON 解析失败：{exc}'
            record['elapsed_ms'] = int((time.time() - started) * 1000)
        except Exception as exc:  # noqa: BLE001
            record['status'] = 'request_failed'
            record['error'] = str(exc)[:200]
            record['elapsed_ms'] = int((time.time() - started) * 1000)

        (out_dir / f'{qid}.sql').write_text(sql or '', encoding='utf-8', newline='\n')
        (out_dir / f'{qid}.meta.json').write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
        run_meta['results'].append({k: record.get(k) for k in ('id', 'status', 'error', 'elapsed_ms')})
        if record['status'] != 'ok':
            problems += 1
        print(f"{qid} {record['status']} {record.get('elapsed_ms', 0)}ms "
              f"tables={len(record.get('tables') or [])} {record.get('error') or ''}".rstrip())

    run_meta['finished_at'] = datetime.now(timezone.utc).isoformat(timespec='seconds')
    (out_dir / f'{args.round}.json').write_text(
        json.dumps(run_meta, ensure_ascii=False, indent=2) + '\n', encoding='utf-8', newline='\n')
    print(f'output={out_dir} ok={len(questions) - problems} problems={problems}')
    return 0 if problems == 0 else 1


if __name__ == '__main__':
    sys.exit(main())
