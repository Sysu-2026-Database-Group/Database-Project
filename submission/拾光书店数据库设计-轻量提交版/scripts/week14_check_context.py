"""校验第 14 周模式上下文与数据库是否一致。

校验项：
    元数据（库名、版本）、表集合、字段名/类型/可空、主键、唯一约束、
    外键、CHECK 数量、字段含义、枚举取值、业务口径引用的列、排除对象。

用法：
    .venv\\Scripts\\python.exe scripts\\week14_check_context.py [--database <库名>]

不一致时逐条打印并返回非零退出码。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pyodbc

try:  # 直接运行脚本时 scripts 目录在 sys.path；作为包导入时走下面的分支
    from week14_build_context import DEFAULT_OUT, build_dsn
except ImportError:
    from scripts.week14_build_context import DEFAULT_OUT, build_dsn

ROOT = Path(__file__).resolve().parents[1]
REQUIRED_RULES = ('可售量', '净销量', '净收入', '退货归集', '订单完成')


def load_context(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _info_schema_type(row) -> str:
    data_type, length, precision, scale, datetime_precision = row
    if data_type in ('varchar', 'char', 'varbinary', 'binary'):
        size = 'max' if length == -1 else str(length)
        return f'{data_type}({size})'
    if data_type in ('nvarchar', 'nchar'):
        size = 'max' if length == -1 else str(length)
        return f'{data_type}({size})'
    if data_type in ('decimal', 'numeric'):
        return f'{data_type}({precision},{scale})'
    if data_type in ('datetime2', 'time', 'datetimeoffset'):
        return f'{data_type}({datetime_precision})'
    return data_type


def collect_issues(context: dict, connection) -> list[str]:
    issues: list[str] = []
    cursor = connection.cursor()

    database, version = cursor.execute(
        "SELECT DB_NAME(), CONVERT(nvarchar(128),SERVERPROPERTY('ProductVersion'))").fetchone()
    if context.get('database', {}).get('name') != database:
        issues.append(f"库名不一致：文件 {context.get('database', {}).get('name')} / 实际 {database}")
    if context.get('database', {}).get('server_version') != version:
        issues.append(f"版本不一致：文件 {context.get('database', {}).get('server_version')} / 实际 {version}")

    file_tables = {table['name']: table for table in context.get('tables', [])}
    db_tables = {r[0] for r in cursor.execute(
        "SELECT name FROM sys.tables WHERE schema_id=SCHEMA_ID('dbo') AND name<>'schema_migration'")}
    missing = sorted(db_tables - set(file_tables))
    extra = sorted(set(file_tables) - db_tables)
    if missing:
        issues.append(f"缺少表：{', '.join(missing)}")
    if extra:
        issues.append(f"多余表：{', '.join(extra)}")

    declared_count = context.get('database', {}).get('column_count')
    actual_columns = cursor.execute(
        "SELECT COUNT(*) FROM INFORMATION_SCHEMA.COLUMNS c "
        "JOIN INFORMATION_SCHEMA.TABLES t ON t.TABLE_SCHEMA=c.TABLE_SCHEMA AND t.TABLE_NAME=c.TABLE_NAME "
        "WHERE c.TABLE_SCHEMA='dbo' AND t.TABLE_TYPE='BASE TABLE' AND c.TABLE_NAME<>'schema_migration'").fetchval()
    if declared_count != actual_columns:
        issues.append(f"字段总数不一致：文件 {declared_count} / 实际 {actual_columns}")

    for table in sorted(db_tables & set(file_tables)):
        entry = file_tables[table]
        if not entry.get('purpose'):
            issues.append(f'{table}：缺少表说明')
        rows = cursor.execute("""
            SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION,
                   NUMERIC_SCALE, DATETIME_PRECISION, IS_NULLABLE
            FROM INFORMATION_SCHEMA.COLUMNS
            WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=?
            ORDER BY ORDINAL_POSITION""", table).fetchall()
        db_columns = {r[0]: {'type': _info_schema_type((r[1], r[2], r[3], r[4], r[5])),
                             'nullable': r[6] == 'YES'} for r in rows}
        file_columns = {c['name']: c for c in entry.get('columns', [])}
        if set(db_columns) != set(file_columns):
            issues.append(f"{table}：字段集合不一致，缺 {sorted(set(db_columns) - set(file_columns))}，"
                          f"多 {sorted(set(file_columns) - set(db_columns))}")
            continue
        for name, db_column in db_columns.items():
            column = file_columns[name]
            if column.get('type') != db_column['type']:
                issues.append(f"{table}.{name}：类型 {column.get('type')} / 实际 {db_column['type']}")
            if bool(column.get('nullable')) != db_column['nullable']:
                issues.append(f"{table}.{name}：可空 {column.get('nullable')} / 实际 {db_column['nullable']}")
            if not str(column.get('description', '')).strip():
                issues.append(f"{table}.{name}：缺少字段说明")

        db_pk = [r[0] for r in cursor.execute("""
            SELECT c.name FROM sys.key_constraints kc
            JOIN sys.index_columns ic ON ic.object_id=kc.parent_object_id AND ic.index_id=kc.unique_index_id
            JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
            JOIN sys.tables t ON t.object_id=kc.parent_object_id
            WHERE kc.type='PK' AND t.name=? ORDER BY ic.key_ordinal""", table)]
        if list(entry.get('primary_key', [])) != db_pk:
            issues.append(f"{table}：主键 {entry.get('primary_key')} / 实际 {db_pk}")

        rows = cursor.execute("""
            SELECT i.name, c.name FROM sys.indexes i
            JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
            JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
            JOIN sys.tables t ON t.object_id=i.object_id
            WHERE i.is_unique=1 AND i.is_primary_key=0 AND t.name=?
            ORDER BY i.name, ic.key_ordinal""", table).fetchall()
        grouped: dict[str, list[str]] = {}
        for index_name, column in rows:
            grouped.setdefault(index_name, []).append(column)
        db_unique = sorted(tuple(columns) for columns in grouped.values())
        file_unique = sorted(tuple(u.get('columns', [])) for u in entry.get('unique', []))
        if file_unique != db_unique:
            issues.append(f"{table}：唯一约束 {file_unique} / 实际 {db_unique}")

        db_fk = sorted((r[0], r[1], r[2]) for r in cursor.execute("""
            SELECT cp.name, tr.name, cr.name
            FROM sys.foreign_keys fk
            JOIN sys.tables tp ON tp.object_id=fk.parent_object_id
            JOIN sys.tables tr ON tr.object_id=fk.referenced_object_id
            JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id=fk.object_id
            JOIN sys.columns cp ON cp.object_id=fkc.parent_object_id AND cp.column_id=fkc.parent_column_id
            JOIN sys.columns cr ON cr.object_id=fkc.referenced_object_id AND cr.column_id=fkc.referenced_column_id
            WHERE tp.name=?""", table))
        file_fk = []
        for fk in entry.get('foreign_keys', []):
            for index, column in enumerate(fk.get('columns', [])):
                file_fk.append((column, fk['references']['table'], fk['references']['columns'][index]))
        if sorted(file_fk) != db_fk:
            issues.append(f"{table}：外键不一致")

        db_check_count = cursor.execute(
            "SELECT COUNT(*) FROM sys.check_constraints cc JOIN sys.tables t ON t.object_id=cc.parent_object_id "
            "WHERE t.name=? AND cc.is_disabled=0", table).fetchval()
        if len(entry.get('checks', [])) != db_check_count:
            issues.append(f"{table}：CHECK 数量 {len(entry.get('checks', []))} / 实际 {db_check_count}")

        check_text = ' '.join(entry.get('checks', []))
        for column in entry.get('columns', []):
            for value in column.get('values', []) or []:
                if value not in check_text:
                    issues.append(f"{table}.{column['name']}：枚举值 {value} 不在 CHECK 中")

    rule_names = {rule.get('name') for rule in context.get('business_rules', [])}
    for name in REQUIRED_RULES:
        if name not in rule_names:
            issues.append(f'缺少业务口径：{name}')
    for rule in context.get('business_rules', []):
        for ref in rule.get('refs', []):
            if '.' not in ref:
                issues.append(f"口径 {rule.get('name')} 的引用格式错误：{ref}")
                continue
            table, column = ref.split('.', 1)
            if table not in file_tables:
                issues.append(f"口径 {rule.get('name')} 引用了不存在的表：{ref}")
            elif column not in {c['name'] for c in file_tables[table]['columns']}:
                issues.append(f"口径 {rule.get('name')} 引用了不存在的字段：{ref}")

    for group in context.get('excluded', []):
        for name in group.get('objects', []):
            if name in file_tables:
                issues.append(f'排除对象仍出现在 tables：{name}')

    if 'TOP' not in json.dumps(context.get('dialect', {}), ensure_ascii=False):
        issues.append('方言说明缺少 TOP（SQL Server 不支持 LIMIT）')

    cursor.close()
    return issues


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--context', default=str(DEFAULT_OUT))
    parser.add_argument('--dsn')
    parser.add_argument('--server', default=r'localhost\SQLEXPRESS')
    parser.add_argument('--database', default='ShiguangBookstoreWeek7StockCheck20261121')
    parser.add_argument('--driver', default='ODBC Driver 18 for SQL Server')
    args = parser.parse_args(argv)

    context = load_context(Path(args.context))
    dsn = args.dsn or build_dsn(args.server, args.database, args.driver)
    with pyodbc.connect(dsn, autocommit=True, timeout=10) as connection:
        issues = collect_issues(context, connection)

    if issues:
        print(f'FAIL {len(issues)} 项不一致：')
        for item in issues:
            print(' -', item)
        return 1
    print(f"PASS 表 {context['database']['table_count']} / 字段 {context['database']['column_count']}，"
          f"主外键、唯一约束、CHECK、字段含义与业务口径均与库一致")
    return 0


if __name__ == '__main__':
    sys.exit(main())
