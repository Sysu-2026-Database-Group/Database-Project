"""生成第 14 周 NL2SQL 的模式上下文（JSON）。

上下文从实际数据库导出，不手写：表、字段、类型、可空、主键、唯一约束、
外键、CHECK、字段含义（MS_Description 或本文件的补充字典）。

用法：
    .venv\\Scripts\\python.exe scripts\\week14_build_context.py --database <库名> [--server localhost\\SQLEXPRESS]

默认输出 db/week-14/schema-context.json。缺少字段含义时直接失败，避免产出
一份“看着完整、实际缺注释”的上下文。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

import pyodbc

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = ROOT / 'db' / 'week-14' / 'schema-context.json'
SCHEMA_VERSION = 'week14-schema-context/1'
EXCLUDED_TABLES = {'schema_migration'}

DIALECT = {
    'product': 'Microsoft SQL Server',
    'limit': 'SELECT TOP (n) ... —— 不支持 LIMIT',
    'current_time': 'SYSDATETIME()',
    'current_date': 'CAST(SYSDATETIME() AS date)',
    'date_add': 'DATEADD(day, n, col)',
    'date_diff': 'DATEDIFF(day, a, b)',
    'string_concat': '+',
    'identifier_quote': '[col]',
    'date_literal': "'YYYY-MM-DD'",
    'notes': [
        '日期区间建议半开：>= @from AND < DATEADD(day, 1, @to)',
        '标识列不可手写，除非 SET IDENTITY_INSERT ON',
        '布尔用 BIT，取值 0/1，不是 TRUE/FALSE',
    ],
}

TABLE_PURPOSES = {
    'book': '图书扩展信息（ISBN、作者、出版社、页数）',
    'card_type': '会员卡档位参数（银卡/金卡的费用与折扣率）',
    'employee': '员工主数据（手机号、姓名、岗位）',
    'fund_flow': '资金流水，记录收支方向、事由与变动前后余额',
    'goods': '商品主数据与库存计数（在架总量、已订量）',
    'goods_return': '退货单头（原销售单、退款金额、经办人、处理时间）',
    'goods_return_item': '退货单明细（商品、数量、按行退款金额）',
    'member': '会员主数据（卡等级、积分余额、开卡与到期时间）',
    'member_contact_history': '会员联系方式变更历史',
    'member_service': '会员卡服务记录（办卡/续费/升级的金额与档位变化）',
    'point_movement': '积分变动流水（消费获得、抵扣使用、退单返还等）',
    'purchase_request': '采购单头（供应商、状态、提交/审批/取消人与时间）',
    'purchase_request_item': '采购单明细（商品、申请数量、批次进价）',
    'reservation': '线上预订单（预订码、手机号、状态、到期时间）',
    'reservation_item': '预订明细（商品、数量）',
    'sale': '销售单头（单号、状态、收银员、会员、金额与折扣）',
    'sale_item': '销售单明细（商品、数量、成交单价快照）',
    'stock_movement': '库存变动流水（类型、变动前后数量、来源单据、经办人）',
    'supplier': '供应商主数据',
    'supplier_quote': '供应商报价记录（商品、报价、上报人）',
    'toy': '文创扩展信息（内部编码、规格）',
}

COLUMN_DESCRIPTIONS = {
    'member_service.id': '服务记录编号',
    'member_service.member_phone': '会员手机号',
    'member_service.operation': '操作类型；当前库中只有 buy（办卡）',
    'member_service.old_level': '变更前卡等级；新办卡为空',
    'member_service.new_level': '变更后卡等级',
    'member_service.old_expiry': '变更前到期日；新办卡为空',
    'member_service.new_expiry': '变更后到期日',
    'member_service.amount': '本次实收金额',
    'member_service.silver_fee': '银卡办卡费快照',
    'member_service.gold_fee': '金卡办卡费快照',
    'member_service.fund_flow_id': '关联的资金流水编号',
    'member_service.handled_by': '经办员工手机号',
    'member_service.handled_at': '办理时间',
    'member_contact_history.id': '变更记录编号',
    'member_contact_history.member_phone': '会员手机号',
    'member_contact_history.old_contact': '变更前联系方式',
    'member_contact_history.new_contact': '变更后联系方式',
    'member_contact_history.changed_by': '操作员工手机号',
    'member_contact_history.changed_at': '变更时间',
}

BUSINESS_RULES = [
    {
        'name': '可售量',
        'rule': '可售量 = stock_total - reserved_qty',
        'refs': ['goods.stock_total', 'goods.reserved_qty'],
        'note': 'stock_total 是在架总量，不是可售量；可售量为 0 表示不可销售',
    },
    {
        'name': '净销量',
        'rule': '净销量 = 销售数量 - 退货数量',
        'refs': ['sale_item.quantity', 'goods_return_item.quantity'],
        'note': '按商品汇总后计算，不按单据行数计算',
    },
    {
        'name': '净收入',
        'rule': '净收入 = 按原价占比分摊到该行的实收 - 该行退款',
        'refs': ['sale.paid_amount', 'sale.subtotal_amount', 'sale_item.quantity',
                 'sale_item.unit_price', 'goods_return_item.refund_amount'],
        'note': '整单实收按行原价占比分摊，不能直接把 paid_amount 加到每个商品上',
    },
    {
        'name': '退货归集',
        'rule': '退货按原销售归集，不按退货时间归集',
        'refs': ['goods_return.sale_id', 'goods_return_item.return_id'],
        'note': '晚于统计区间的退货仍冲减原销售所在区间',
    },
    {
        'name': '订单完成',
        'rule': '销售事务提交即完成，sale 没有“已完成”状态',
        'refs': ['sale.status'],
        'note': 'status 只有 已付 / 部分退款 / 已全退',
    },
    {
        'name': '金额与时间口径',
        'rule': '金额均为 decimal(10,2) 元；sale.sold_at 是成交时间，stock_movement.changed_at 是库存变动时间',
        'refs': ['sale.paid_amount', 'sale.sold_at', 'stock_movement.changed_at'],
        'note': '不同表的“时间”含义不同，跨表比较前先确认字段',
    },
    {
        'name': '会员折扣与积分',
        'rule': '银卡 0.95、金卡 0.90 折扣；100 积分抵 1 元；积分获取 = 实付金额取整',
        'refs': ['card_type.discount_rate', 'sale.discount_rate', 'sale.point_deduction_amount',
                 'member.points_balance', 'point_movement.points'],
        'note': '计价顺序为先打折、后扣积分；未办卡会员按原价',
    },
]

EXCLUDED_OBJECTS = [
    {
        'schema': 'auth',
        'objects': ['employee_credential', 'member_access', 'member_contact'],
        'reason': '登录凭据与会员访问令牌，含密码哈希，禁止提供给模型',
    },
    {
        'schema': 'api',
        'objects': ['sale_request', 'operation_request', 'reservation_request', 'reservation_cancellation'],
        'reason': '请求幂等日志，不属于业务查询对象，result_json 体积大',
    },
    {
        'schema': 'dbo',
        'objects': ['schema_migration'],
        'reason': '迁移元数据，业务查询不使用',
    },
]


def build_dsn(server: str, database: str, driver: str) -> str:
    return (f'DRIVER={{{driver}}};SERVER={{{server}}};DATABASE={{{database}}};'
            'Encrypt=yes;TrustServerCertificate=yes;Trusted_Connection=yes;')


def format_type(type_name: str, max_length: int, precision: int, scale: int) -> str:
    if type_name in ('varchar', 'char', 'varbinary', 'binary'):
        size = 'max' if max_length == -1 else str(max_length)
        return f'{type_name}({size})'
    if type_name in ('nvarchar', 'nchar'):
        size = 'max' if max_length == -1 else str(max_length // 2)
        return f'{type_name}({size})'
    if type_name in ('decimal', 'numeric'):
        return f'{type_name}({precision},{scale})'
    if type_name in ('datetime2', 'time', 'datetimeoffset'):
        return f'{type_name}({scale})'
    return type_name


_ENUM_PAIR = re.compile(r"\[([A-Za-z0-9_]+)\]\s*=\s*N'([^']*)'")
_ENUM_IN = re.compile(r"\[([A-Za-z0-9_]+)\]\s+IN\s*\(([^()]*)\)")


def enum_values(checks):
    """从 CHECK 定义中抽取“某字段等于若干枚举值”的取值列表。"""
    values = {}
    for definition in checks:
        pairs = _ENUM_PAIR.findall(definition)
        by_column = {}
        for column, value in pairs:
            by_column.setdefault(column, []).append(value)
        for column, items in by_column.items():
            others = [c for c in _ENUM_PAIR.findall(definition) if c[0] != column]
            if len(items) < 2 or others:
                continue
            current = values.setdefault(column, [])
            for item in items:
                if item not in current:
                    current.append(item)
        for column, body in _ENUM_IN.findall(definition):
            items = re.findall(r"N'([^']*)'", body)
            if len(items) >= 2:
                current = values.setdefault(column, [])
                for item in items:
                    if item not in current:
                        current.append(item)
    return values


def _rows(cursor, sql):
    cursor.execute(sql)
    return cursor.fetchall()


def fetch_schema(connection) -> dict:
    cursor = connection.cursor()
    version, edition, collation, database = cursor.execute(
        "SELECT CONVERT(nvarchar(128),SERVERPROPERTY('ProductVersion')),"
        " CONVERT(nvarchar(128),SERVERPROPERTY('Edition')),"
        " CONVERT(nvarchar(128),DATABASEPROPERTYEX(DB_NAME(),'Collation')), DB_NAME()").fetchone()

    tables = [r[0] for r in _rows(cursor,
        "SELECT name FROM sys.tables WHERE schema_id=SCHEMA_ID('dbo') ORDER BY name")]
    tables = [name for name in tables if name not in EXCLUDED_TABLES]

    columns = {}
    for name, column_id, column, type_name, max_length, precision, scale, nullable, identity, computed, default, description in _rows(cursor, """
        SELECT t.name, c.column_id, c.name, ty.name, c.max_length, c.precision, c.scale,
               c.is_nullable, c.is_identity, c.is_computed, dc.definition,
               CONVERT(nvarchar(400), ep.value)
        FROM sys.tables t
        JOIN sys.columns c ON c.object_id=t.object_id
        JOIN sys.types ty ON ty.user_type_id=c.user_type_id
        LEFT JOIN sys.default_constraints dc
               ON dc.parent_object_id=c.object_id AND dc.parent_column_id=c.column_id
        LEFT JOIN sys.extended_properties ep
               ON ep.major_id=c.object_id AND ep.minor_id=c.column_id AND ep.name='MS_Description'
        WHERE t.schema_id=SCHEMA_ID('dbo') AND t.name<>'schema_migration'
        ORDER BY t.name, c.column_id"""):
        columns.setdefault(name, []).append({
            'name': column,
            'type': format_type(type_name, max_length, precision, scale),
            'nullable': bool(nullable),
            '_identity': bool(identity),
            '_computed': bool(computed),
            'default': default,
            'description': description,
        })

    primary_keys = {}
    for table, column in _rows(cursor, """
        SELECT t.name, c.name
        FROM sys.key_constraints kc
        JOIN sys.tables t ON t.object_id=kc.parent_object_id
        JOIN sys.index_columns ic ON ic.object_id=kc.parent_object_id AND ic.index_id=kc.unique_index_id
        JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
        WHERE kc.type='PK' AND t.schema_id=SCHEMA_ID('dbo')
        ORDER BY t.name, ic.key_ordinal"""):
        primary_keys.setdefault(table, []).append(column)

    unique = {}
    current = None
    for table, index, column, filter_definition in _rows(cursor, """
        SELECT t.name, i.name, c.name, i.filter_definition
        FROM sys.indexes i
        JOIN sys.tables t ON t.object_id=i.object_id
        JOIN sys.index_columns ic ON ic.object_id=i.object_id AND ic.index_id=i.index_id
        JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
        WHERE i.is_unique=1 AND i.is_primary_key=0
          AND t.schema_id=SCHEMA_ID('dbo') AND t.name<>'schema_migration'
        ORDER BY t.name, i.name, ic.key_ordinal"""):
        key = (table, index, filter_definition)
        if key != current:
            entry = {'columns': []}
            if filter_definition:
                entry['filter'] = filter_definition
            unique.setdefault(table, []).append(entry)
            current = key
        unique[table][-1]['columns'].append(column)

    foreign_keys = {}
    for table, name, column, ref_table, ref_column, on_delete, on_update, ordinal in _rows(cursor, """
        SELECT tp.name, fk.name, cp.name, tr.name, cr.name,
               fk.delete_referential_action_desc, fk.update_referential_action_desc,
               fkc.constraint_column_id
        FROM sys.foreign_keys fk
        JOIN sys.tables tp ON tp.object_id=fk.parent_object_id
        JOIN sys.tables tr ON tr.object_id=fk.referenced_object_id
        JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id=fk.object_id
        JOIN sys.columns cp ON cp.object_id=fkc.parent_object_id AND cp.column_id=fkc.parent_column_id
        JOIN sys.columns cr ON cr.object_id=fkc.referenced_object_id AND cr.column_id=fkc.referenced_column_id
        WHERE tp.schema_id=SCHEMA_ID('dbo')
        ORDER BY tp.name, fk.name, fkc.constraint_column_id"""):
        entry = foreign_keys.setdefault((table, name), {
            'columns': [], 'references': {'table': ref_table, 'columns': []},
            'on_delete': on_delete, 'on_update': on_update})
        entry['columns'].append(column)
        entry['references']['columns'].append(ref_column)

    checks = {}
    for table, definition in _rows(cursor, """
        SELECT t.name, cc.definition
        FROM sys.check_constraints cc
        JOIN sys.tables t ON t.object_id=cc.parent_object_id
        WHERE t.schema_id=SCHEMA_ID('dbo') AND cc.is_disabled=0
        ORDER BY t.name, cc.name"""):
        checks.setdefault(table, []).append(definition)

    cursor.close()
    return {
        'database': database,
        'sql_server_version': version,
        'edition': edition,
        'collation': collation,
        'tables': tables,
        'columns': columns,
        'primary_keys': primary_keys,
        'unique': unique,
        'foreign_keys': foreign_keys,
        'checks': checks,
    }


def build_context(connection) -> dict:
    schema = fetch_schema(connection)
    context_tables = []
    column_count = 0
    for table in schema['tables']:
        purpose = TABLE_PURPOSES.get(table)
        if not purpose:
            raise SystemExit(f'缺少表说明：{table}，请补 TABLE_PURPOSES')
        enums = enum_values(schema['checks'].get(table, []))
        columns = []
        for column in schema['columns'][table]:
            description = column['description'] or COLUMN_DESCRIPTIONS.get(f"{table}.{column['name']}")
            if not description:
                raise SystemExit(f'缺少字段说明：{table}.{column["name"]}')
            item = {
                'name': column['name'],
                'type': column['type'],
                'nullable': column['nullable'],
                'description': description.strip(),
            }
            if column['_identity']:
                item['identity'] = True
            if column['_computed']:
                item['computed'] = True
            if column['default']:
                item['default'] = column['default']
            if column['name'] in enums:
                item['values'] = enums[column['name']]
            columns.append(item)
            column_count += 1
        entry = {
            'name': table,
            'purpose': purpose,
            'primary_key': schema['primary_keys'].get(table, []),
            'unique': schema['unique'].get(table, []),
            'foreign_keys': [
                {**fk, 'columns': list(fk['columns'])}
                for (name, fk) in sorted(schema['foreign_keys'].items()) if name[0] == table
            ],
            'checks': schema['checks'].get(table, []),
            'columns': columns,
        }
        context_tables.append(entry)

    return {
        'schema_version': SCHEMA_VERSION,
        'database': {
            'name': schema['database'],
            'server_version': schema['sql_server_version'],
            'edition': schema['edition'],
            'collation': schema['collation'],
            'default_schema': 'dbo',
            'table_count': len(context_tables),
            'column_count': column_count,
        },
        'dialect': DIALECT,
        'business_rules': BUSINESS_RULES,
        'excluded': EXCLUDED_OBJECTS,
        'tables': context_tables,
    }


def write_context(context: dict, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(context, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--dsn', help='完整 ODBC 连接串；提供后忽略 server/database')
    parser.add_argument('--server', default=r'localhost\SQLEXPRESS')
    parser.add_argument('--database', default='ShiguangBookstoreWeek7StockCheck20261121')
    parser.add_argument('--driver', default='ODBC Driver 18 for SQL Server')
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)

    dsn = args.dsn or build_dsn(args.server, args.database, args.driver)
    with pyodbc.connect(dsn, autocommit=True, timeout=10) as connection:
        context = build_context(connection)
    path = Path(args.out)
    write_context(context, path)
    print(f"context={path}")
    print(f"tables={context['database']['table_count']} columns={context['database']['column_count']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
