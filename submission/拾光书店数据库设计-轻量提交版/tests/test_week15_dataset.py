"""第 15 周合成数据和真实数据库数据集的自动化检查。

无数据库测试验证固定种子、日历、单据和库存守恒；设置 WEEK15_DSN 后，
额外核对 SQL Server 中已生成的数据集。"""
from __future__ import annotations

import os
import sys
import unittest
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from week15_generate_sales import (  # noqa: E402
    DATASET_ID,
    END_DATE,
    EXPECTED_DAYS,
    PRODUCTS,
    RANDOM_SEED,
    START_DATE,
    generate_synthetic,
)

DSN = os.environ.get('WEEK15_DSN')


class Week15SyntheticDataTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = generate_synthetic()

    def test_fixed_dates_and_calendar_types(self):
        self.assertEqual(EXPECTED_DAYS, 90)
        self.assertEqual(START_DATE.isoformat(), '2026-09-17')
        self.assertEqual(END_DATE.isoformat(), '2026-12-15')
        self.assertEqual(len(self.data.calendar), 90)
        self.assertEqual(
            {row['day_type'] for row in self.data.calendar},
            {'工作日', '周末', '节假日'},
        )
        self.assertTrue(all(
            row['is_holiday'] == (row['holiday_name'] is not None)
            for row in self.data.calendar
        ))

    def test_fixed_seed_is_reproducible(self):
        same = generate_synthetic(RANDOM_SEED)
        self.assertEqual(self.data.counts(), same.counts())
        self.assertEqual(self.data.sales, same.sales)
        self.assertEqual(self.data.returns, same.returns)
        self.assertEqual(self.data.inventory, same.inventory)

        different = generate_synthetic(RANDOM_SEED + 1)
        self.assertNotEqual(self.data.inventory, different.inventory)

    def test_product_day_rows_are_complete_and_inventory_is_conserved(self):
        self.assertEqual(
            len(self.data.inventory),
            len(PRODUCTS) * EXPECTED_DAYS,
        )
        self.assertEqual(
            len({(row['goods_id'], row['snapshot_date']) for row in self.data.inventory}),
            len(self.data.inventory),
        )
        by_product = defaultdict(list)
        for row in self.data.inventory:
            by_product[row['goods_id']].append(row)
        for product_rows in by_product.values():
            product_rows.sort(key=lambda row: row['snapshot_date'])
            self.assertEqual(len(product_rows), EXPECTED_DAYS)
            for index, row in enumerate(product_rows):
                self.assertEqual(
                    row['closing_stock'],
                    row['opening_stock'] + row['stock_in'] + row['return_in'] - row['gross_out'],
                )
                self.assertEqual(
                    row['is_stockout'],
                    row['gross_out'] < row['unconstrained_demand'],
                )
                if index:
                    self.assertEqual(
                        row['opening_stock'],
                        product_rows[index - 1]['closing_stock'],
                    )

    def test_sales_returns_and_statuses_are_consistent(self):
        self.assertTrue(self.data.sales)
        self.assertTrue(self.data.returns)
        self.assertEqual(
            len({row['id'] for row in self.data.sales}),
            len(self.data.sales),
        )
        self.assertEqual(
            len({row['id'] for row in self.data.sale_items}),
            len(self.data.sale_items),
        )

        item_by_id = {row['id']: row for row in self.data.sale_items}
        returned_by_item = defaultdict(int)
        returned_by_sale = defaultdict(int)
        for row in self.data.return_items:
            item = item_by_id[row['sale_item_id']]
            returned_by_item[row['sale_item_id']] += row['quantity']
            returned_by_sale[item['sale_id']] += row['quantity']
        self.assertTrue(all(
            returned_quantity <= item_by_id[item_id]['quantity']
            for item_id, returned_quantity in returned_by_item.items()
        ))

        status_by_sale = {row['id']: row['status'] for row in self.data.sales}
        for sale in self.data.sales:
            item = next(row for row in self.data.sale_items if row['sale_id'] == sale['id'])
            returned = returned_by_sale[sale['id']]
            expected = (
                '已全退' if returned == item['quantity']
                else ('部分退款' if returned else '已付')
            )
            self.assertEqual(status_by_sale[sale['id']], expected)

        sold_by_product_date = defaultdict(int)
        for item in self.data.sale_items:
            sale = next(row for row in self.data.sales if row['id'] == item['sale_id'])
            sold_by_product_date[(item['goods_id'], sale['sold_at'].date())] += item['quantity']
        for row in self.data.inventory:
            key = (row['goods_id'], row['snapshot_date'])
            self.assertEqual(row['gross_out'], sold_by_product_date.get(key, 0))

    def test_all_synthetic_sales_statuses_are_exercised(self):
        self.assertEqual(
            {row['status'] for row in self.data.sales},
            {'已付', '部分退款', '已全退'},
        )


@unittest.skipUnless(DSN, '未配置 WEEK15_DSN，跳过真实数据库核对')
class Week15DatabaseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import pyodbc

        cls.connection = pyodbc.connect(DSN, autocommit=True)

    @classmethod
    def tearDownClass(cls):
        cls.connection.close()

    def scalar(self, sql, *parameters):
        return self.connection.cursor().execute(sql, *parameters).fetchone()[0]

    def test_database_dataset_matches_manifest_and_source(self):
        manifest = self.connection.cursor().execute(
            """
            SELECT product_count, expected_rows, start_date, end_date, train_end_date
            FROM week15.dataset_manifest
            WHERE dataset_id = ?
            """,
            DATASET_ID,
        ).fetchone()
        self.assertIsNotNone(manifest)
        self.assertEqual(manifest.product_count, 6)
        self.assertEqual(manifest.expected_rows, 540)
        self.assertEqual(manifest.start_date.isoformat(), '2026-09-17')
        self.assertEqual(manifest.end_date.isoformat(), '2026-12-15')
        self.assertEqual(manifest.train_end_date.isoformat(), '2026-11-15')

        self.assertEqual(
            self.scalar(
                'SELECT COUNT(*) FROM week15.feature_dataset WHERE dataset_id = ?',
                DATASET_ID,
            ),
            540,
        )
        self.assertEqual(
            self.scalar(
                """
                SELECT COUNT(*)
                FROM week15.feature_dataset
                WHERE dataset_id = ?
                  AND net_units <> gross_units - return_units
                """,
                DATASET_ID,
            ),
            0,
        )
        self.assertEqual(
            self.scalar(
                """
                SELECT COUNT(*)
                FROM week15.feature_dataset
                WHERE dataset_id = ? AND split = 'train'
                """,
                DATASET_ID,
            ),
            360,
        )
        self.assertEqual(
            self.scalar(
                """
                SELECT COUNT(*)
                FROM week15.feature_dataset
                WHERE dataset_id = ? AND split = 'test'
                """,
                DATASET_ID,
            ),
            180,
        )
        self.assertEqual(
            self.scalar(
                """
                SELECT SUM(gross_units)
                FROM week15.feature_dataset
                WHERE dataset_id = ?
                """,
                DATASET_ID,
            ),
            self.scalar(
                """
                SELECT SUM(si.quantity)
                FROM week15.sale AS s
                JOIN week15.sale_item AS si ON si.sale_id = s.id
                WHERE s.sold_at >= '2026-09-17'
                  AND s.sold_at < '2026-12-16'
                """
            ),
        )


if __name__ == '__main__':
    unittest.main()
