"""第 17 周验收副本准备/验收/清理脚本。

prepare：从本机已有 Week6Runner 基线或仓库脚本新建的基线复制出独立的
         ShiguangBookstoreWeek7Week15Verify* 副本，部署经营侧入口对象、
         第 15 周固定种子数据和第 17 周对象，并构建预测样例与商品种子。
accept： 在副本内重置验收状态，以受限库管身份调用一次预测补货事务，输出摘要。
cleanup：仅删除匹配前缀的验收副本及本次创建的临时基线库，不触碰其他数据库。
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import pyodbc

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / 'scripts'
RESULTS = ROOT / 'db' / 'results' / 'week-17'
LOGS = RESULTS / 'logs'
DEFAULT_SERVER = r'localhost\SQLEXPRESS'
VERIFY_PREFIX = 'ShiguangBookstoreWeek7Week15Verify'
VERIFY_PATTERN = re.compile(r'^ShiguangBookstoreWeek7Week15Verify[A-Za-z0-9_]*$')
TEMP_SOURCE_PATTERN = re.compile(r'^ShiguangBookstoreWeek6RunnerW17[A-Za-z0-9_]*$')
SOURCE_PATTERN = re.compile(r'^ShiguangBookstoreWeek6Runner[A-Za-z0-9_]*$')
DB_NAME_PATTERN = re.compile(r'^[A-Za-z][A-Za-z0-9_]{0,63}$')
EMPLOYEE_INVENTORY = '13800000002'
ACCEPT_USER = 'week17_accept_inventory'

TARGET_SCRIPTS = (
    'entry-foundation.sql',
    'function.sql',
    'procedure.sql',
    'sale-entry.sql',
    'workspace-entry.sql',
    'operations-entry.sql',
    'shop-entry.sql',
    'reservation-entry.sql',
    'management-entry.sql',
    'member-entry.sql',
    'return-entry.sql',
    'checks/application-baseline-check.sql',
    'checks/application-permissions-check.sql',
)
WEEK17_SCRIPTS = (
    'week-17/setup.sql',
    'week-17/procedure.sql',
)
BASELINE_SCRIPTS = (
    'schema.sql',
    'sample-data.sql',
    'checks/verify.sql',
    'constraint-ddl.sql',
    'view.sql',
    'migration.sql',
    'checks/migration-check.sql',
    'application-baseline.sql',
    'checks/application-baseline-check.sql',
    'tests/application-baseline.sql',
    'sample-data-week-6.sql',
    'migration-stock-before-after.sql',
    'trigger.sql',
    'regression.sql',
)


def sqlcmd_path() -> str:
    path = shutil.which('sqlcmd')
    if not path:
        raise RuntimeError('找不到 sqlcmd；请安装 SQL Server 命令行工具并加入 PATH。')
    return path


def parse_driver(requested: str | None = None) -> str:
    drivers = list(pyodbc.drivers())
    if requested:
        if requested not in drivers:
            raise RuntimeError(f'未安装 ODBC 驱动：{requested}')
        return requested
    for preferred in ('ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server'):
        if preferred in drivers:
            return preferred
    raise RuntimeError('需要 ODBC Driver 17 或 18 for SQL Server。')


def admin_connect(server: str, driver: str, database: str = 'master') -> pyodbc.Connection:
    connection_string = (
        f'DRIVER={{{driver}}};SERVER={server};DATABASE={database};'
        'Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=no;'
    )
    return pyodbc.connect(connection_string, autocommit=True, timeout=5)


def databases(connection: pyodbc.Connection) -> list[str]:
    return [row[0] for row in connection.cursor().execute(
        'SELECT name FROM sys.databases ORDER BY name'
    ).fetchall()]


def drop_database(connection: pyodbc.Connection, name: str) -> None:
    if not DB_NAME_PATTERN.fullmatch(name):
        raise RuntimeError(f'拒绝删除非法库名：{name!r}')
    cursor = connection.cursor()
    if cursor.execute('SELECT DB_ID(?)', name).fetchone()[0] is None:
        return
    cursor.execute(f'ALTER DATABASE [{name}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE;')
    cursor.execute(f'DROP DATABASE [{name}];')


def run_sqlcmd(server: str, database: str, script: Path, variables: dict[str, str] | None,
               log_path: Path) -> None:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    arguments = [
        sqlcmd_path(), '-S', server, '-E', '-C', '-b', '-f', '65001', '-l', '10', '-t', '240',
        '-d', database, '-i', str(script),
    ]
    for key, value in (variables or {}).items():
        arguments.extend(['-v', f'{key}={value}'])
    completed = subprocess.run(
        arguments, cwd=str(ROOT), capture_output=True, text=True, encoding='utf-8', errors='replace'
    )
    output = (completed.stdout or '') + (completed.stderr or '')
    log_path.write_text(output, encoding='utf8')
    if completed.returncode != 0:
        tail = '\n'.join(output.splitlines()[-12:])
        raise RuntimeError(f'sqlcmd 执行失败（{completed.returncode}）：{script}\n{tail}')


def run_python(arguments: list[str], log_path: Path) -> str:
    log_path.parent.mkdir(parents=True, exist_ok=True)
    completed = subprocess.run(
        [sys.executable, '-X', 'utf8', *arguments], cwd=str(ROOT),
        capture_output=True, text=True, encoding='utf-8', errors='replace',
    )
    output = (completed.stdout or '') + (completed.stderr or '')
    log_path.write_text(output, encoding='utf8')
    if completed.returncode != 0:
        tail = '\n'.join(output.splitlines()[-16:])
        raise RuntimeError(f'脚本执行失败（{completed.returncode}）：{arguments[0]}\n{tail}')
    return completed.stdout


def ensure_baseline_source(connection: pyodbc.Connection, server: str, requested: str | None,
                           logs: Path) -> tuple[str, bool]:
    names = databases(connection)
    if requested:
        if not SOURCE_PATTERN.fullmatch(requested) or requested not in names:
            raise RuntimeError(f'源库必须是已存在的 Week6Runner 基线库：{requested}')
        return requested, False
    candidates = sorted(name for name in names if SOURCE_PATTERN.fullmatch(name))
    if candidates:
        return candidates[-1], False
    source = 'ShiguangBookstoreWeek6RunnerW17' + time.strftime('%Y%m%d%H%M%S')
    print(f'[prepare] 未找到 Week6Runner 基线，按仓库脚本新建临时源库 {source}')
    for script in BASELINE_SCRIPTS:
        run_sqlcmd(server, 'master', ROOT / 'db' / script, {'DatabaseName': source},
                   logs / f'source_{Path(script).stem}.txt')
    return source, True


def prepare(args: argparse.Namespace) -> dict[str, Any]:
    if not VERIFY_PATTERN.fullmatch(args.database):
        raise RuntimeError(f'验收副本名称必须以 {VERIFY_PREFIX} 开头：{args.database}')
    driver = parse_driver(args.driver)
    logs = Path(args.log_dir)
    results = Path(args.results_dir)
    connection = admin_connect(args.server, driver)
    try:
        existing = databases(connection)
        if args.database in existing:
            if not args.recreate:
                raise RuntimeError(f'目标验收库已存在：{args.database}；如需重建请传 --recreate。')
            print(f'[prepare] 删除已有验收副本 {args.database}')
            drop_database(connection, args.database)
        source, created_source = ensure_baseline_source(connection, args.server, args.source_database, logs)
        print(f'[prepare] 基线源库：{source}；目标验收库：{args.database}')
        run_sqlcmd(
            args.server, 'master', ROOT / 'db' / 'prepare-entry-copy.sql',
            {'DatabaseName': args.database, 'SourceDatabaseName': source},
            logs / 'target_copy.txt',
        )
        for script in TARGET_SCRIPTS:
            print(f'[prepare] 部署 db/{script}')
            run_sqlcmd(args.server, 'master', ROOT / 'db' / script,
                       {'DatabaseName': args.database},
                       logs / f'target_{Path(script).stem}.txt')
        print('[prepare] 生成第 15 周固定种子数据和特征数据集')
        run_python([
            str(SCRIPTS / 'week15_generate_sales.py'), '--server', args.server,
            '--database', args.database, '--reset',
        ], logs / 'week15_generate_sales.txt')
        for script in WEEK17_SCRIPTS:
            print(f'[prepare] 部署 db/{script}')
            run_sqlcmd(args.server, 'master', ROOT / 'db' / script,
                       {'DatabaseName': args.database},
                       logs / f'target_{Path(script).stem}.txt')
        print('[prepare] 构建第 17 周预测样例与商品种子')
        stdout = run_python([
            str(SCRIPTS / 'week17_build_sample.py'), '--server', args.server,
            '--database', args.database, '--output-dir', str(results / 'sample'),
        ], logs / 'week17_build_sample.txt')
        sample_meta = json.loads(stdout)
        state = {
            'server': args.server,
            'database': args.database,
            'source_database': source,
            'created_source': created_source,
            'prepared_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
            'sample': sample_meta,
        }
        logs.mkdir(parents=True, exist_ok=True)
        (logs / 'prepare_state.json').write_text(
            json.dumps(state, ensure_ascii=False, indent=2) + '\n', encoding='utf8'
        )
        return state
    finally:
        connection.close()


def ensure_accept_user(connection: pyodbc.Connection) -> None:
    cursor = connection.cursor()
    cursor.execute(
        """
        IF DATABASE_PRINCIPAL_ID(?) IS NULL
        BEGIN
            CREATE USER [week17_accept_inventory] WITHOUT LOGIN;
            ALTER ROLE bookstore_app_inventory ADD MEMBER [week17_accept_inventory];
        END
        """,
        ACCEPT_USER,
    )


def accept(args: argparse.Namespace) -> None:
    if not VERIFY_PATTERN.fullmatch(args.database):
        raise RuntimeError(f'只允许在验收副本执行 accept：{args.database}')
    driver = parse_driver(args.driver)
    connection = admin_connect(args.server, driver, args.database)
    try:
        cursor = connection.cursor()
        cursor.execute('SELECT run_id FROM week17.fn_latest_valid_run(?)', args.prediction_date)
        found = cursor.fetchone()
        if found is None:
            raise RuntimeError(f'验收副本中没有 {args.prediction_date} 的有效批次。')
        run_id = int(found[0])
        cursor.execute('DROP TRIGGER IF EXISTS week17.trg_w17_test_fail_success;')
        cursor.execute('DELETE FROM week17.restock_feedback;')
        cursor.execute('DELETE FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL;')
        cursor.execute(
            """
            UPDATE g SET stock_total=pr.current_stock, reserved_qty=0
            FROM dbo.goods g
            JOIN week16.prediction_result pr ON pr.goods_id=g.id AND pr.run_id=?
            """,
            run_id,
        )
        cursor.execute(
            """
            IF NOT EXISTS (SELECT 1 FROM auth.employee_credential WHERE employee_phone=?)
                INSERT auth.employee_credential(employee_phone,password_hash,enabled,session_version)
                VALUES (?,?,1,1)
            """,
            EMPLOYEE_INVENTORY, EMPLOYEE_INVENTORY, 'week17-verify-placeholder-password-hash',
        )
        ensure_accept_user(connection)
        summary: list[tuple[Any, ...]] = []
        try:
            cursor.execute(f"EXECUTE AS USER=N'{ACCEPT_USER}';")
            cursor.execute(
                'EXEC api.usp_restock_from_prediction ?,?,?,?',
                EMPLOYEE_INVENTORY, 1, args.prediction_date, None,
            )
            summary = [tuple(row) for row in cursor.fetchall()]
            while cursor.nextset():
                pass
        finally:
            try:
                cursor.execute('REVERT;')
            except pyodbc.Error:
                pass
        payload = {
            'database': args.database,
            'prediction_date': args.prediction_date.isoformat(),
            'run_id': run_id,
            'items': [
                {
                    'run_id': row[0], 'prediction_date': str(row[1]), 'goods_id': row[2],
                    'suggested_units': row[3], 'actual_units': row[4], 'status': row[5],
                    'stock_before': row[6], 'stock_after': row[7], 'reason': row[8],
                }
                for row in summary
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    finally:
        connection.close()


def cleanup(args: argparse.Namespace) -> None:
    if not VERIFY_PATTERN.fullmatch(args.database):
        raise RuntimeError(f'cleanup 只删除匹配 {VERIFY_PREFIX}* 的验收库：{args.database}')
    driver = parse_driver(args.driver)
    connection = admin_connect(args.server, driver)
    try:
        drop_database(connection, args.database)
        dropped = [args.database]
        if args.source_database:
            if TEMP_SOURCE_PATTERN.fullmatch(args.source_database):
                drop_database(connection, args.source_database)
                dropped.append(args.source_database)
            else:
                raise RuntimeError('只允许清理脚本创建的临时基线库（ShiguangBookstoreWeek6RunnerW17*）。')
        remaining_verify = [name for name in databases(connection) if VERIFY_PATTERN.fullmatch(name)]
        print(json.dumps({
            'dropped': dropped,
            'remaining_verify_databases': remaining_verify,
        }, ensure_ascii=False, indent=2))
    finally:
        connection.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('prepare', 'accept', 'cleanup'))
    parser.add_argument('--server', default=DEFAULT_SERVER)
    parser.add_argument('--database', default=VERIFY_PREFIX)
    parser.add_argument('--driver', default=None)
    parser.add_argument('--source-database', default=None)
    parser.add_argument('--prediction-date', type=lambda value: __import__('datetime').date.fromisoformat(value),
                        default=__import__('datetime').date(2026, 12, 16))
    parser.add_argument('--recreate', action='store_true')
    parser.add_argument('--log-dir', default=str(LOGS))
    parser.add_argument('--results-dir', default=str(RESULTS))
    args = parser.parse_args()
    try:
        if args.command == 'prepare':
            state = prepare(args)
            print(json.dumps(state, ensure_ascii=False, indent=2))
        elif args.command == 'accept':
            accept(args)
        else:
            cleanup(args)
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
