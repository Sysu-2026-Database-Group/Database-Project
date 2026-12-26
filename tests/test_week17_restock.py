"""第 17 周：预测驱动补货事务测试。

纯计算用例验证样例预测口径；数据库集成用例需设置 WEEK17_TEST_ADMIN_DSN，
且强制只能连接 ShiguangBookstoreWeek7Week15Verify* 独立验收副本。
"""
from __future__ import annotations

import csv
import json
import os
import secrets
import sys
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from week17_build_sample import (  # noqa: E402
    ADJUST_GOODS_ID, FEATURES, SAMPLE_GOODS, forecast_group, validate_histories,
)

DSN = os.environ.get('WEEK17_TEST_ADMIN_DSN')
PREDICTION_DATE = date(2026, 12, 16)
EMPLOYEE_INVENTORY = '13800000002'
TEST_GOODS = list(SAMPLE_GOODS)


class SampleForecastUnitTests(unittest.TestCase):
    def test_sample_forecast_matches_expected(self) -> None:
        path = ROOT / 'db' / 'results' / 'week-15' / 'full_dataset.csv'
        if not path.exists():
            self.skipTest('缺少第 15 周完整数据集 CSV')
        with path.open(encoding='utf8') as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            if int(row['goods_id']) == ADJUST_GOODS_ID and row['sales_date'] == '2026-12-15':
                row['closing_stock'] = '5'
        groups = validate_histories(rows, set(TEST_GOODS))
        results = {gid: forecast_group(group, (0, 0)) for gid, group in groups.items()}
        sample = results[ADJUST_GOODS_ID]
        self.assertEqual(sample['current_stock'], 5)
        self.assertEqual(sample['forecast_units'], 6)
        self.assertEqual(sample['safety_stock'], 8)
        self.assertEqual(sample['suggested_units'], 9)
        self.assertEqual(sample['avg_7'], Decimal('8.0000'))
        self.assertAlmostEqual(sample['raw_prediction'], 5.1891337077139434, places=8)
        for gid in TEST_GOODS:
            if gid != ADJUST_GOODS_ID:
                self.assertEqual(results[gid]['suggested_units'], 0, f'goods {gid}')


@unittest.skipUnless(DSN, '未配置 WEEK17_TEST_ADMIN_DSN，跳过真实数据库集成测试')
class RestockDatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        import pyodbc

        cls.connection = pyodbc.connect(DSN, autocommit=True, timeout=5)
        cursor = cls.connection.cursor()
        database = cursor.execute('SELECT DB_NAME()').fetchval()
        if not database.startswith('ShiguangBookstoreWeek7Week15Verify'):
            raise RuntimeError('Week17 集成测试只能在 ShiguangBookstoreWeek7Week15Verify* 验收副本执行')
        if cursor.execute("SELECT OBJECT_ID(N'week17.restock_feedback',N'U')").fetchval() is None:
            raise RuntimeError('缺少 week17.restock_feedback，请先执行 prepare 子命令')
        cls.user = 'w17test_inv_' + secrets.token_hex(4)
        cursor.execute(
            f'CREATE USER [{cls.user}] WITHOUT LOGIN; '
            f'ALTER ROLE bookstore_app_inventory ADD MEMBER [{cls.user}];'
        )
        cursor.execute(
            """
            IF NOT EXISTS (SELECT 1 FROM auth.employee_credential WHERE employee_phone=?)
                INSERT auth.employee_credential(employee_phone,password_hash,enabled,session_version)
                VALUES (?,?,1,1)
            """,
            EMPLOYEE_INVENTORY, EMPLOYEE_INVENTORY, 'week17-verify-placeholder-password-hash',
        )
        selected = cursor.execute(
            'SELECT run_id FROM week17.fn_latest_valid_run(?)', PREDICTION_DATE
        ).fetchone()
        if selected is None:
            raise RuntimeError('验收副本没有 2026-12-16 的有效预测批次')
        cls.run_id = int(selected[0])
        cls.current_stocks = {
            int(gid): int(stock)
            for gid, stock in cursor.execute(
                'SELECT goods_id,current_stock FROM week16.prediction_result WHERE run_id=?',
                cls.run_id,
            ).fetchall()
        }

    @classmethod
    def tearDownClass(cls) -> None:
        cursor = cls.connection.cursor()
        try:
            cursor.execute('DROP TRIGGER IF EXISTS week17.trg_w17_test_fail_success;')
            cursor.execute(f'DROP USER IF EXISTS [{cls.user}];')
        finally:
            cls.connection.close()

    def setUp(self) -> None:
        cursor = self.connection.cursor()
        cursor.execute('DROP TRIGGER IF EXISTS week17.trg_w17_test_fail_success;')
        cursor.execute('DELETE FROM week17.restock_feedback;')
        cursor.execute('DELETE FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL;')
        cursor.execute(
            """
            UPDATE g SET stock_total=pr.current_stock, reserved_qty=0
            FROM dbo.goods g
            JOIN week16.prediction_result pr ON pr.goods_id=g.id AND pr.run_id=?
            WHERE g.id BETWEEN 101 AND 106
            """,
            self.run_id,
        )
        cursor.execute(
            """
            IF NOT EXISTS (SELECT 1 FROM auth.employee_credential WHERE employee_phone=?)
                INSERT auth.employee_credential(employee_phone,password_hash,enabled,session_version)
                VALUES (?,?,1,1)
            """,
            EMPLOYEE_INVENTORY, EMPLOYEE_INVENTORY, 'week17-verify-placeholder-password-hash',
        )
        missing = [gid for gid in TEST_GOODS if self.scalar('SELECT COUNT(*) FROM dbo.goods WHERE id=?', gid) != 1]
        if missing:
            self.fail(f'验收副本缺少商品种子：{missing}')

    def scalar(self, sql: str, *parameters):
        return self.connection.cursor().execute(sql, parameters).fetchval()

    def rows(self, sql: str, *parameters):
        return [tuple(row) for row in self.connection.cursor().execute(sql, parameters).fetchall()]

    def call_restock(self, adjustments: str | None = None, prediction_date=PREDICTION_DATE,
                     expect_error: bool = False):
        import pyodbc

        cursor = self.connection.cursor()
        error_message = None
        summary: list[tuple] = []
        cursor.execute(f"EXECUTE AS USER=N'{self.user}';")
        try:
            cursor.execute(
                'EXEC api.usp_restock_from_prediction ?,?,?,?',
                EMPLOYEE_INVENTORY, 1, prediction_date, adjustments,
            )
            while True:
                if cursor.description:
                    summary.extend(tuple(row) for row in cursor.fetchall())
                if not cursor.nextset():
                    break
        except pyodbc.Error as exc:
            error_message = str(exc)
            if not expect_error:
                raise
        finally:
            cursor.execute('REVERT;')
        if expect_error and error_message is None:
            self.fail('预期过程报错，但调用成功')
        return summary, error_message

    def test_selection_latest_valid_only(self) -> None:
        selected, _ = self.call_restock(prediction_date=date(2026, 12, 30), expect_error=True)
        self.assertEqual(selected, [])
        failed_id = self.scalar(
            "SELECT TOP 1 run_id FROM week16.prediction_run WHERE status='FAILED' ORDER BY finished_at DESC"
        )
        wrong_date_id = self.scalar(
            "SELECT TOP 1 run_id FROM week16.prediction_run WHERE status='SUCCESS' AND prediction_date='2026-12-18'"
        )
        incomplete_id = self.scalar(
            """
            SELECT TOP 1 r.run_id FROM week16.prediction_run r
            WHERE r.status='SUCCESS' AND r.prediction_date=?
              AND (SELECT COUNT(*) FROM week16.prediction_result pr WHERE pr.run_id=r.run_id)=5
            """,
            PREDICTION_DATE,
        )
        older_valid_id = self.scalar(
            """
            SELECT TOP 1 r.run_id FROM week16.prediction_run r
            WHERE r.status='SUCCESS' AND r.prediction_date=? AND r.run_id<>?
              AND (SELECT COUNT(*) FROM week16.prediction_result pr WHERE pr.run_id=r.run_id)=6
            ORDER BY r.finished_at ASC
            """,
            PREDICTION_DATE, self.run_id,
        )
        sample_finished = self.scalar(
            'SELECT finished_at FROM week16.prediction_run WHERE run_id=?', self.run_id
        )
        for run_id in (failed_id, wrong_date_id, incomplete_id):
            self.assertIsNotNone(run_id)
            finished = self.scalar('SELECT finished_at FROM week16.prediction_run WHERE run_id=?', run_id)
            self.assertGreater(finished, sample_finished)
        self.assertIsNotNone(older_valid_id)
        older_finished = self.scalar('SELECT finished_at FROM week16.prediction_run WHERE run_id=?', older_valid_id)
        self.assertLess(older_finished, sample_finished)
        function_run = self.scalar('SELECT run_id FROM week17.fn_latest_valid_run(?)', PREDICTION_DATE)
        self.assertEqual(function_run, self.run_id)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM week17.restock_feedback'), 0)
        _, message = self.call_restock(prediction_date=date(2026, 12, 30), expect_error=True)
        self.assertIn('没有有效的预测批次', message or '')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL'), 0)

    def test_full_batch_success_and_no_need(self) -> None:
        summary, _ = self.call_restock()
        self.assertEqual(len(summary), 6)
        self.assertTrue(all(int(row[0]) == self.run_id for row in summary))
        feedback = self.rows(
            """
            SELECT goods_id,suggested_units,actual_units,stock_before,stock_after,status,reason
            FROM week17.restock_feedback WHERE run_id=? ORDER BY goods_id
            """,
            self.run_id,
        )
        self.assertEqual(len(feedback), 6)
        by_goods = {int(row[0]): row for row in feedback}
        self.assertEqual(by_goods[105][1:6], (9, 9, 5, 14, '成功'))
        self.assertIsNone(by_goods[105][6])
        for gid in (101, 102, 103, 104, 106):
            self.assertEqual(by_goods[gid][1:6], (0, 0, self.current_stocks[gid], self.current_stocks[gid], '无需补货'))
        self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), 14)
        for gid in (101, 102, 103, 104, 106):
            self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=?', gid), self.current_stocks[gid])
        movements = self.rows(
            """
            SELECT goods_id,change_type,quantity,stock_before,stock_after,request_id,sale_id,
                   return_item_id,prediction_run_id,changed_by
            FROM dbo.stock_movement WHERE prediction_run_id=? ORDER BY id
            """,
            self.run_id,
        )
        self.assertEqual(len(movements), 1)
        self.assertEqual(
            movements[0],
            (105, '购入', 9, 5, 14, None, None, None, self.run_id, EMPLOYEE_INVENTORY),
        )

    def test_actual_override_reason_and_validation(self) -> None:
        invalid_cases = (
            ('缺原因', json.dumps([{'goods_id': 105, 'actual_units': 8}])),
            ('负数', json.dumps([{'goods_id': 105, 'actual_units': -1, 'reason': 'x'}])),
            ('小数', json.dumps([{'goods_id': 105, 'actual_units': 1.5, 'reason': 'x'}])),
            ('字符串', json.dumps([{'goods_id': 105, 'actual_units': '8', 'reason': 'x'}])),
            ('零建议量给正数', json.dumps([{'goods_id': 101, 'actual_units': 1, 'reason': 'x'}])),
            ('未知商品', json.dumps([{'goods_id': 999, 'actual_units': 1, 'reason': 'x'}])),
            ('重复商品', json.dumps([
                {'goods_id': 105, 'actual_units': 8, 'reason': 'x'},
                {'goods_id': 105, 'actual_units': 9, 'reason': 'y'},
            ])),
            ('非数组', '{"goods_id":105}'),
            ('非法JSON', '{not json'),
        )
        for label, payload in invalid_cases:
            with self.subTest(case=label):
                _, message = self.call_restock(adjustments=payload, expect_error=True)
                self.assertTrue(message, f'{label} 应报错')
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM week17.restock_feedback'), 0)
        self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), 5)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL'), 0)

        valid = json.dumps([{'goods_id': 105, 'actual_units': 8, 'reason': '到货复核调整'}])
        summary, _ = self.call_restock(adjustments=valid)
        self.assertEqual(len(summary), 6)
        row = self.rows(
            'SELECT actual_units,stock_before,stock_after,status,reason FROM week17.restock_feedback WHERE goods_id=105'
        )[0]
        self.assertEqual(row, (8, 5, 13, '成功', '到货复核调整'))
        self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), 13)
        self.assertEqual(
            self.scalar('SELECT quantity FROM dbo.stock_movement WHERE prediction_run_id=? AND goods_id=105', self.run_id),
            8,
        )

        # 实际量 0 且有原因：成功后不改库存、不写流水，反馈为成功。
        self.setUp()
        zero = json.dumps([{'goods_id': 105, 'actual_units': 0, 'reason': '暂缓入库'}])
        summary, _ = self.call_restock(adjustments=zero)
        self.assertEqual(len(summary), 6)
        self.assertEqual(
            self.rows(
                'SELECT actual_units,stock_before,stock_after,status,reason FROM week17.restock_feedback WHERE goods_id=105'
            )[0],
            (0, 5, 5, '成功', '暂缓入库'),
        )
        self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), 5)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL'), 0)

    def test_duplicate_prevention(self) -> None:
        self.call_restock()
        before = self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105')
        _, message = self.call_restock(expect_error=True)
        self.assertIn('不能重复补货', message or '')
        self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), before)
        self.assertEqual(self.scalar('SELECT COUNT(*) FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL'), 1)
        handled = self.scalar(
            "SELECT COUNT(*) FROM week17.restock_feedback WHERE run_id=? AND status IN (N'成功',N'无需补货')",
            self.run_id,
        )
        self.assertEqual(handled, 6)
        failed = self.rows(
            'SELECT goods_id,suggested_units,actual_units,status,failure_reason FROM week17.restock_feedback WHERE status=N\'失败\''
        )
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0][0], 101)
        self.assertIn('不能重复补货', failed[0][4])

    def test_failure_rollback_and_independent_feedback(self) -> None:
        cursor = self.connection.cursor()
        cursor.execute(
            """
            CREATE OR ALTER TRIGGER week17.trg_w17_test_fail_success
            ON week17.restock_feedback AFTER INSERT
            AS
            BEGIN
                SET NOCOUNT ON;
                IF EXISTS (SELECT 1 FROM inserted WHERE status=N'成功')
                    THROW 53499,N'注入失败：测试触发器',1;
            END;
            """
        )
        try:
            _, message = self.call_restock(expect_error=True)
            self.assertIn('注入失败', message or '')
            self.assertEqual(self.scalar('SELECT @@TRANCOUNT'), 0)
            self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), 5)
            for gid in (101, 102, 103, 104, 106):
                self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=?', gid), self.current_stocks[gid])
            self.assertEqual(self.scalar('SELECT COUNT(*) FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL'), 0)
            failed = self.rows(
                """
                SELECT goods_id,suggested_units,actual_units,stock_before,stock_after,status,failure_reason
                FROM week17.restock_feedback WHERE run_id=? AND status=N'失败'
                """,
                self.run_id,
            )
            self.assertEqual(len(failed), 1)
            self.assertEqual(failed[0][0], 105)
            self.assertEqual(failed[0][1], 9)
            self.assertEqual(failed[0][2], 9)
            self.assertIsNone(failed[0][3])
            self.assertIsNone(failed[0][4])
            self.assertIn('注入失败', failed[0][6])
            handled = self.scalar(
                "SELECT COUNT(*) FROM week17.restock_feedback WHERE run_id=? AND status IN (N'成功',N'无需补货')",
                self.run_id,
            )
            self.assertEqual(handled, 0)
        finally:
            cursor.execute('DROP TRIGGER IF EXISTS week17.trg_w17_test_fail_success;')

        # 仅有失败反馈时允许重试；成功后旧失败记录仍保留可查。
        summary, _ = self.call_restock()
        self.assertEqual(len(summary), 6)
        self.assertEqual(self.scalar('SELECT stock_total FROM dbo.goods WHERE id=105'), 14)
        self.assertEqual(
            self.scalar("SELECT COUNT(*) FROM week17.restock_feedback WHERE run_id=? AND status=N'失败'", self.run_id),
            1,
        )
        self.assertEqual(
            self.scalar(
                "SELECT COUNT(*) FROM week17.restock_feedback WHERE run_id=? AND status IN (N'成功',N'无需补货')",
                self.run_id,
            ),
            6,
        )

    def test_missing_goods_failure_rollback(self) -> None:
        saved = self.rows(
            """
            SELECT id,category,name,book_isbn,toy_code,on_shelf,price,created_by
            FROM dbo.goods WHERE id=105
            """
        )
        self.assertEqual(len(saved), 1)
        cursor = self.connection.cursor()
        cursor.execute('DELETE FROM dbo.goods WHERE id=105;')
        try:
            _, message = self.call_restock(expect_error=True)
            self.assertIn('补货商品不存在', message or '')
            self.assertEqual(self.scalar('SELECT @@TRANCOUNT'), 0)
            # 101—104 的无需补货反馈与 105 之前写入均随整批回滚，仅失败反馈独立留存。
            self.assertEqual(self.scalar('SELECT COUNT(*) FROM week17.restock_feedback'), 1)
            failed = self.rows(
                'SELECT goods_id,status,failure_reason FROM week17.restock_feedback WHERE status=N\'失败\''
            )
            self.assertEqual(len(failed), 1)
            self.assertEqual(failed[0][0], 105)
            self.assertIn('补货商品不存在', failed[0][2])
            self.assertEqual(self.scalar('SELECT COUNT(*) FROM dbo.stock_movement WHERE prediction_run_id IS NOT NULL'), 0)
        finally:
            cursor.execute('SET IDENTITY_INSERT dbo.goods ON;')
            cursor.execute(
                """
                INSERT dbo.goods(id,category,name,book_isbn,toy_code,on_shelf,price,stock_total,reserved_qty,created_by)
                VALUES (?,?,?,?,?,?,?,5,0,?)
                """,
                *saved[0],
            )
            cursor.execute('SET IDENTITY_INSERT dbo.goods OFF;')


if __name__ == '__main__':
    unittest.main()
