"""第 14 周模式上下文与数据库的一致性测试。

覆盖：表集合、字段（名称/类型/可空/含义）、主键、唯一约束、外键、
CHECK 支撑的枚举、业务口径引用、敏感对象排除。

需要真实数据库，通过 WEEK14_DSN 提供连接串；未配置时跳过。

    set WEEK14_DSN=DRIVER={ODBC Driver 18 for SQL Server};SERVER={localhost\SQLEXPRESS};...
    .venv\\Scripts\\python.exe -m unittest tests.test_week14_schema_context -v
"""
import json
import os
import unittest
from pathlib import Path

import pyodbc

from scripts.week14_check_context import collect_issues, load_context

ROOT = Path(__file__).resolve().parents[1]
CONTEXT = ROOT / 'db' / 'week-14' / 'schema-context.json'
DSN = os.environ.get('WEEK14_DSN')


@unittest.skipUnless(DSN, '未配置 WEEK14_DSN，跳过与真实库的比对')
class SchemaContextTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.connection = pyodbc.connect(DSN, autocommit=True, timeout=10)
        cls.addClassCleanup(cls.connection.close)
        cls.cursor = cls.connection.cursor()
        cls.addClassCleanup(cls.cursor.close)
        cls.context = load_context(CONTEXT)
        cls.tables = {table['name']: table for table in cls.context['tables']}

    def db_tables(self):
        return {row[0] for row in self.cursor.execute(
            "SELECT name FROM sys.tables WHERE schema_id=SCHEMA_ID('dbo') AND name<>'schema_migration'")}

    def test_context_matches_database(self):
        """整份文件与库逐项比对，任何差异都算失败。"""
        issues = collect_issues(self.context, self.connection)
        self.assertEqual([], issues)

    def test_table_coverage(self):
        """表集合与库完全一致，且每张表都有用途说明。"""
        self.assertEqual(self.db_tables(), set(self.tables))
        for name, table in self.tables.items():
            self.assertTrue(table['purpose'].strip(), f'{name} 缺少用途说明')
            self.assertTrue(table['columns'], f'{name} 没有字段')

    def test_column_coverage_and_metadata(self):
        """字段名、类型、可空、含义与实际库一致；总数与元数据自洽。"""
        total = 0
        for name, table in self.tables.items():
            rows = self.cursor.execute("""
                SELECT COLUMN_NAME, DATA_TYPE, CHARACTER_MAXIMUM_LENGTH, NUMERIC_PRECISION,
                       NUMERIC_SCALE, DATETIME_PRECISION, IS_NULLABLE
                FROM INFORMATION_SCHEMA.COLUMNS
                WHERE TABLE_SCHEMA='dbo' AND TABLE_NAME=?
                ORDER BY ORDINAL_POSITION""", name).fetchall()
            self.assertEqual(len(rows), len(table['columns']), f'{name} 字段数不一致')
            for (column, data_type, length, precision, scale, datetime_precision, nullable), item in zip(
                    rows, table['columns']):
                self.assertEqual(column, item['name'], f'{name} 字段顺序或名称不一致')
                self.assertTrue(item['type'], f'{name}.{column} 缺少类型')
                self.assertIn(item['type'], {
                    data_type,
                    f'{data_type}({length})' if length not in (None, -1) else f'{data_type}(max)',
                    f'{data_type}({precision},{scale})' if precision is not None else data_type,
                    f'{data_type}({datetime_precision})' if datetime_precision is not None else data_type,
                }, f'{name}.{column} 类型 {item["type"]} 与库 {data_type} 不符')
                self.assertEqual(nullable == 'YES', bool(item['nullable']), f'{name}.{column} 可空不一致')
                self.assertTrue(item['description'].strip(), f'{name}.{column} 缺少字段含义')
                total += 1
        self.assertEqual(total, self.context['database']['column_count'])
        self.assertEqual(total, len([c for t in self.tables.values() for c in t['columns']]))

    def test_primary_keys(self):
        """每张表都有主键，且与库一致。"""
        for name in self.tables:
            expected = [row[0] for row in self.cursor.execute("""
                SELECT c.name FROM sys.key_constraints kc
                JOIN sys.index_columns ic ON ic.object_id=kc.parent_object_id AND ic.index_id=kc.unique_index_id
                JOIN sys.columns c ON c.object_id=ic.object_id AND c.column_id=ic.column_id
                JOIN sys.tables t ON t.object_id=kc.parent_object_id
                WHERE kc.type='PK' AND t.name=? ORDER BY ic.key_ordinal""", name)]
            self.assertTrue(expected, f'{name} 在库中没有主键')
            self.assertEqual(expected, self.tables[name]['primary_key'], f'{name} 主键不一致')

    def test_unique_constraints_cover_business_keys(self):
        """唯一约束包含业务键：销售单号、商品 ISBN、预订取货。"""
        sale_unique = [tuple(u['columns']) for u in self.tables['sale']['unique']]
        self.assertIn(('no',), sale_unique)
        self.assertIn(('reservation_id',), sale_unique)
        goods_unique = [tuple(u['columns']) for u in self.tables['goods']['unique']]
        self.assertIn(('book_isbn',), goods_unique)

    def test_foreign_keys(self):
        """外键数量与库一致，且引用的表和列都在上下文里。"""
        db_total = self.cursor.execute("""
            SELECT COUNT(*) FROM sys.foreign_key_columns fkc
            JOIN sys.tables t ON t.object_id=fkc.parent_object_id
            WHERE t.schema_id=SCHEMA_ID('dbo') AND t.name<>'schema_migration'""").fetchval()
        file_total = sum(len(fk['columns']) for table in self.tables.values() for fk in table['foreign_keys'])
        self.assertEqual(db_total, file_total)
        for table in self.tables.values():
            for fk in table['foreign_keys']:
                target = fk['references']['table']
                self.assertIn(target, self.tables, f'{table["name"]} 的外键指向了未收录的表 {target}')
                columns = {c['name'] for c in self.tables[target]['columns']}
                for column in fk['references']['columns']:
                    self.assertIn(column, columns, f'{table["name"]} 外键指向 {target}.{column} 不存在')

    def test_enum_values_backed_by_checks(self):
        """字段枚举值必须出现在该表的 CHECK 定义中，避免凭印象写状态。"""
        found = 0
        for table in self.tables.values():
            checks = ' '.join(table['checks'])
            for column in table['columns']:
                for value in column.get('values', []):
                    self.assertIn(value, checks, f'{table["name"]}.{column["name"]} 的 {value} 不在 CHECK 中')
                    found += 1
        self.assertGreater(found, 0, '没有任何枚举字段，说明 CHECK 解析失效')

    def test_business_rules_reference_real_columns(self):
        """业务口径必须存在，且引用的表/字段都真实存在。"""
        names = {rule['name'] for rule in self.context['business_rules']}
        for required in ('可售量', '净销量', '净收入', '退货归集', '订单完成'):
            self.assertIn(required, names)
        for rule in self.context['business_rules']:
            self.assertTrue(rule['rule'].strip())
            for ref in rule['refs']:
                table, column = ref.split('.', 1)
                self.assertIn(table, self.tables, f'口径 {rule["name"]} 引用了不存在的表 {table}')
                self.assertIn(column, {c['name'] for c in self.tables[table]['columns']},
                              f'口径 {rule["name"]} 引用了不存在的字段 {ref}')

    def test_sensitive_objects_are_excluded(self):
        """凭据与请求日志不得进入上下文（排除清单里可以点名，但不进 tables）。"""
        raw = json.dumps(self.context['tables'], ensure_ascii=False).lower()
        for name in ('employee_credential', 'password_hash', 'member_access', 'sale_request'):
            self.assertNotIn(name, raw)
        self.assertNotIn('schema_migration', self.tables)

    def test_dialect_mentions_sql_server_constraints(self):
        """方言段必须写清 TOP 与日期写法，避免模型输出 LIMIT。"""
        dialect = json.dumps(self.context['dialect'], ensure_ascii=False)
        self.assertIn('TOP', dialect)
        self.assertIn('DATEADD', dialect)


if __name__ == '__main__':
    unittest.main()
