"""生成并装载第 15 周的 90 天合成业务数据。

默认连接本机 SQL Server 的独立实验库 ShiguangBookstoreWeek15，在 week15
模式中写入商品、销售、退货和库存快照，再调用数据库过程生成每日特征。

用法：
    python scripts/week15_generate_sales.py --reset
    python scripts/week15_generate_sales.py --server localhost --database ShiguangBookstoreWeek15 --reset

脚本固定日期范围和随机种子。数据库必须显式命名为 Week15 实验库，--reset
只清理该库的 week15 模式，不接触正常经营数据。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from random import Random
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL = ROOT / 'db' / 'week-15' / 'schema.sql'
FEATURE_SQL = ROOT / 'db' / 'week-15' / 'feature_dataset.sql'
CHECK_SQL = ROOT / 'db' / 'week-15' / 'check_feature_dataset.sql'

DATASET_ID = 'week15-sales-v1'
START_DATE = date(2026, 9, 17)
END_DATE = date(2026, 12, 15)
TRAIN_END_DATE = date(2026, 11, 15)
RANDOM_SEED = 15152026
EXPECTED_DAYS = 90
TRAIN_DAYS = 60
TEST_DAYS = 30


@dataclass(frozen=True)
class Product:
    id: int
    category: str
    name: str
    price: float
    base_demand: int
    weekend_effect: int
    holiday_effect: int
    trend_per_day: float
    noise_sigma: float
    initial_stock: int
    receipt_offset: int


PRODUCTS = (
    Product(101, '图书', '经典文学', 49.80, 10, 4, 5, 0.00, 2.0, 70, 8),
    Product(102, '图书', '计算机基础', 68.00, 8, 1, -2, 0.02, 2.0, 56, 9),
    Product(103, '图书', '儿童绘本', 36.00, 10, 7, 6, 0.00, 2.5, 70, 10),
    Product(104, '图书', '考试教辅', 42.00, 9, 3, -4, -0.01, 2.0, 63, 11),
    Product(105, '文创', '文创笔记本', 29.80, 6, 2, 4, 0.01, 1.5, 42, 12),
    Product(106, '文创', '文学书签', 19.80, 4, 3, 2, 0.00, 1.2, 28, 13),
)

HOLIDAYS = {
    date(2026, 9, 25): '中秋节',
    **{date(2026, 10, day): '国庆节' for day in range(1, 8)},
}


@dataclass
class PendingReturn:
    sale_id: int
    sale_item_id: int
    goods_id: int
    quantity: int
    unit_price: float


@dataclass
class SyntheticData:
    goods: list[dict[str, Any]]
    calendar: list[dict[str, Any]]
    sales: list[dict[str, Any]]
    sale_items: list[dict[str, Any]]
    returns: list[dict[str, Any]]
    return_items: list[dict[str, Any]]
    inventory: list[dict[str, Any]]
    manifest: dict[str, Any]

    def counts(self) -> dict[str, int]:
        return {
            'goods': len(self.goods),
            'calendar': len(self.calendar),
            'sales': len(self.sales),
            'sale_items': len(self.sale_items),
            'returns': len(self.returns),
            'return_items': len(self.return_items),
            'inventory_snapshots': len(self.inventory),
        }


def date_range(start: date, end: date) -> list[date]:
    if end < start:
        raise ValueError('end 必须不早于 start')
    return [start + timedelta(days=offset) for offset in range((end - start).days + 1)]


def split_quantity(total: int, rng: Random) -> list[int]:
    """把一天的销量拆为 1—3 张正数量销售单，数量之和保持不变。"""
    if total <= 0:
        return []
    order_count = min(total, rng.randint(1, 3))
    if order_count == 1:
        return [total]
    remaining = total
    quantities: list[int] = []
    for orders_left in range(order_count, 1, -1):
        maximum = remaining - (orders_left - 1)
        quantity = rng.randint(1, maximum)
        quantities.append(quantity)
        remaining -= quantity
    quantities.append(remaining)
    rng.shuffle(quantities)
    return quantities


def build_calendar(start: date, end: date) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for current in date_range(start, end):
        iso_weekday = current.isoweekday()
        is_weekend = iso_weekday >= 6
        holiday_name = HOLIDAYS.get(current)
        is_holiday = holiday_name is not None
        day_type = '节假日' if is_holiday else ('周末' if is_weekend else '工作日')
        rows.append({
            'calendar_date': current,
            'day_of_week': iso_weekday,
            'day_type': day_type,
            'is_weekend': is_weekend,
            'is_holiday': is_holiday,
            'holiday_name': holiday_name,
            'is_makeup_workday': False,
        })
    return rows


def generate_synthetic(
    seed: int = RANDOM_SEED,
    start: date = START_DATE,
    end: date = END_DATE,
) -> SyntheticData:
    """生成满足单据、明细、状态和库存守恒关系的合成数据。"""
    rng = Random(seed)
    dates = date_range(start, end)
    calendar = build_calendar(start, end)
    calendar_by_date = {row['calendar_date']: row for row in calendar}

    goods = [
        {
            'id': product.id,
            'category': product.category,
            'name': product.name,
            'on_shelf': True,
            'price': product.price,
            'launch_date': start,
        }
        for product in PRODUCTS
    ]
    sales: list[dict[str, Any]] = []
    sale_by_id: dict[int, dict[str, Any]] = {}
    sale_items: list[dict[str, Any]] = []
    returns: list[dict[str, Any]] = []
    return_items: list[dict[str, Any]] = []
    inventory: list[dict[str, Any]] = []
    scheduled_returns: dict[date, list[PendingReturn]] = defaultdict(list)
    returned_by_sale: dict[int, int] = defaultdict(int)
    last_stock = {product.id: product.initial_stock for product in PRODUCTS}
    next_sale_id = 1
    next_sale_item_id = 1
    next_return_id = 1
    next_return_item_id = 1

    for day_index, current in enumerate(dates):
        calendar_row = calendar_by_date[current]
        return_by_goods: dict[int, int] = defaultdict(int)

        # 昨天及以前售出的少数明细在 1—5 天后发生退货；退货只在处理日入库。
        for pending in scheduled_returns[current]:
            return_time = datetime.combine(
                current,
                time(hour=rng.randint(9, 19), minute=rng.randint(0, 59)),
            )
            return_row = {
                'id': next_return_id,
                'no': f'W15R{next_return_id:08d}',
                'sale_id': pending.sale_id,
                'handled_at': return_time,
                'refund_amount': round(pending.unit_price * pending.quantity, 2),
            }
            returns.append(return_row)
            return_items.append({
                'id': next_return_item_id,
                'return_id': next_return_id,
                'sale_item_id': pending.sale_item_id,
                'quantity': pending.quantity,
                'refund_amount': return_row['refund_amount'],
            })
            returned_by_sale[pending.sale_id] += pending.quantity
            return_by_goods[pending.goods_id] += pending.quantity
            next_return_id += 1
            next_return_item_id += 1

        for product in PRODUCTS:
            opening_stock = last_stock[product.id]
            stock_in = (
                product.base_demand * 16
                if day_index > 0 and day_index % 14 == product.receipt_offset
                else 0
            )
            return_in = return_by_goods[product.id]

            seasonal = (
                product.base_demand
                + (product.weekend_effect if calendar_row['is_weekend'] else 0)
                + (product.holiday_effect if calendar_row['is_holiday'] else 0)
                + product.trend_per_day * day_index
            )
            unconstrained_demand = max(
                0,
                round(seasonal + rng.gauss(0.0, product.noise_sigma)),
            )
            available = opening_stock + stock_in + return_in
            gross_out = min(unconstrained_demand, available)
            is_stockout = gross_out < unconstrained_demand
            closing_stock = available - gross_out

            inventory.append({
                'goods_id': product.id,
                'snapshot_date': current,
                'opening_stock': opening_stock,
                'stock_in': stock_in,
                'gross_out': gross_out,
                'return_in': return_in,
                'closing_stock': closing_stock,
                'unconstrained_demand': unconstrained_demand,
                'is_stockout': is_stockout,
            })
            last_stock[product.id] = closing_stock

            for quantity in split_quantity(gross_out, rng):
                sold_at = datetime.combine(
                    current,
                    time(hour=rng.randint(10, 21), minute=rng.randint(0, 59)),
                )
                amount = round(product.price * quantity, 2)
                sale = {
                    'id': next_sale_id,
                    'no': f'W15S{next_sale_id:08d}',
                    'status': '已付',
                    'sold_at': sold_at,
                    'subtotal_amount': amount,
                    'paid_amount': amount,
                }
                sale_item = {
                    'id': next_sale_item_id,
                    'sale_id': next_sale_id,
                    'goods_id': product.id,
                    'quantity': quantity,
                    'unit_price': product.price,
                }
                sales.append(sale)
                sale_by_id[next_sale_id] = sale
                sale_items.append(sale_item)

                return_delay = rng.randint(1, 5)
                return_date = current + timedelta(days=return_delay)
                if return_date <= end and rng.random() < 0.035:
                    return_quantity = (
                        quantity
                        if quantity == 1 or rng.random() < 0.18
                        else rng.randint(1, quantity)
                    )
                    scheduled_returns[return_date].append(PendingReturn(
                        sale_id=next_sale_id,
                        sale_item_id=next_sale_item_id,
                        goods_id=product.id,
                        quantity=return_quantity,
                        unit_price=product.price,
                    ))

                next_sale_id += 1
                next_sale_item_id += 1

    for sale_id, returned_quantity in returned_by_sale.items():
        sale_item = next(item for item in sale_items if item['sale_id'] == sale_id)
        if returned_quantity >= sale_item['quantity']:
            sale_by_id[sale_id]['status'] = '已全退'
        elif returned_quantity > 0:
            sale_by_id[sale_id]['status'] = '部分退款'

    expected_rows = len(PRODUCTS) * len(dates)
    manifest = {
        'dataset_id': DATASET_ID,
        'start_date': start,
        'end_date': end,
        'train_end_date': TRAIN_END_DATE,
        'random_seed': seed,
        'product_count': len(PRODUCTS),
        'expected_rows': expected_rows,
        'status_rule': '保留所有已提交销售；状态变化不回删原销量，退货按处理日扣减',
        'definition_note': '净销量=当日销售明细数量-当日退货明细数量；无交易补0；一商品一天一行',
    }
    if not (start <= manifest['train_end_date'] < end):
        raise ValueError('固定训练截止日期不在当前日期范围内')

    return SyntheticData(
        goods=goods,
        calendar=calendar,
        sales=sales,
        sale_items=sale_items,
        returns=returns,
        return_items=return_items,
        inventory=inventory,
        manifest=manifest,
    )


def sql_batches(path: Path) -> list[str]:
    batches: list[str] = []
    current: list[str] = []
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        if re.fullmatch(r'\s*GO\s*', line, flags=re.IGNORECASE):
            if any(part.strip() for part in current):
                batches.append('\n'.join(current))
            current = []
        else:
            current.append(line)
    if any(part.strip() for part in current):
        batches.append('\n'.join(current))
    return batches


def choose_driver(requested: str | None) -> str:
    drivers = list(__import__('pyodbc').drivers())
    if requested:
        if requested not in drivers:
            raise RuntimeError(f'未安装 ODBC 驱动：{requested}')
        return requested
    for preferred in ('ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server'):
        if preferred in drivers:
            return preferred
    raise RuntimeError('需要 ODBC Driver 17 或 18 for SQL Server。')


def connection_string(server: str, database: str, driver: str) -> str:
    return (
        f'DRIVER={{{driver}}};SERVER={server};DATABASE={database};'
        'Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=no;'
    )


def connect(server: str, database: str, driver: str):
    import pyodbc

    return pyodbc.connect(
        connection_string(server, database, driver),
        autocommit=True,
    )


def ensure_database(server: str, database: str, driver: str) -> None:
    if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', database):
        raise ValueError('数据库名只能包含 ASCII 字母、数字和下划线。')
    if 'Week15' not in database:
        raise ValueError('为防止写入经营库，数据库名必须明确包含 Week15。')
    connection = connect(server, 'master', driver)
    try:
        cursor = connection.cursor()
        exists = cursor.execute(
            'SELECT DB_ID(?)',
            database,
        ).fetchone()[0]
        if exists is None:
            cursor.execute(f'CREATE DATABASE [{database}]')
    finally:
        connection.close()


def insert_rows(cursor, sql: str, rows: list[tuple[Any, ...]]) -> None:
    if rows:
        cursor.executemany(sql, rows)


def clear_week15_data(cursor) -> None:
    tables = (
        'feature_dataset',
        'dataset_manifest',
        'goods_return_item',
        'goods_return',
        'sale_item',
        'sale',
        'inventory_snapshot',
        'calendar_day',
        'goods',
    )
    for table in tables:
        cursor.execute(f'DELETE FROM week15.{table}')


def schema_exists(cursor) -> bool:
    return cursor.execute(
        "SELECT CASE WHEN SCHEMA_ID(N'week15') IS NULL THEN 0 ELSE 1 END"
    ).fetchone()[0] == 1


def load_data(server: str, database: str, driver: str, reset: bool) -> SyntheticData:
    ensure_database(server, database, driver)
    data = generate_synthetic()
    connection = connect(server, database, driver)
    try:
        for batch in sql_batches(SCHEMA_SQL):
            connection.cursor().execute(batch)

        cursor = connection.cursor()
        table_count = cursor.execute(
            """
            SELECT (
                (SELECT COUNT(*) FROM week15.goods)
                + (SELECT COUNT(*) FROM week15.sale)
                + (SELECT COUNT(*) FROM week15.inventory_snapshot)
            )
            """
        ).fetchone()[0]
        if table_count and not reset:
            raise RuntimeError(
                f'{database} 已含第 15 周数据；如确认重建请显式传入 --reset。'
            )

        cursor.execute('BEGIN TRANSACTION')
        try:
            if reset:
                clear_week15_data(cursor)

            insert_rows(
                cursor,
                """
                INSERT INTO week15.goods
                    (id, category, name, on_shelf, price, launch_date)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['id'],
                        row['category'],
                        row['name'],
                        row['on_shelf'],
                        row['price'],
                        row['launch_date'],
                    )
                    for row in data.goods
                ],
            )
            insert_rows(
                cursor,
                """
                INSERT INTO week15.calendar_day
                    (calendar_date, day_of_week, day_type, is_weekend, is_holiday,
                     holiday_name, is_makeup_workday)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['calendar_date'],
                        row['day_of_week'],
                        row['day_type'],
                        row['is_weekend'],
                        row['is_holiday'],
                        row['holiday_name'],
                        row['is_makeup_workday'],
                    )
                    for row in data.calendar
                ],
            )
            insert_rows(
                cursor,
                """
                INSERT INTO week15.sale
                    (id, no, status, sold_at, subtotal_amount, paid_amount)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['id'],
                        row['no'],
                        row['status'],
                        row['sold_at'],
                        row['subtotal_amount'],
                        row['paid_amount'],
                    )
                    for row in data.sales
                ],
            )
            insert_rows(
                cursor,
                """
                INSERT INTO week15.sale_item
                    (id, sale_id, goods_id, quantity, unit_price)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['id'],
                        row['sale_id'],
                        row['goods_id'],
                        row['quantity'],
                        row['unit_price'],
                    )
                    for row in data.sale_items
                ],
            )
            insert_rows(
                cursor,
                """
                INSERT INTO week15.goods_return
                    (id, no, sale_id, handled_at, refund_amount)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['id'],
                        row['no'],
                        row['sale_id'],
                        row['handled_at'],
                        row['refund_amount'],
                    )
                    for row in data.returns
                ],
            )
            insert_rows(
                cursor,
                """
                INSERT INTO week15.goods_return_item
                    (id, return_id, sale_item_id, quantity, refund_amount)
                VALUES (?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['id'],
                        row['return_id'],
                        row['sale_item_id'],
                        row['quantity'],
                        row['refund_amount'],
                    )
                    for row in data.return_items
                ],
            )
            insert_rows(
                cursor,
                """
                INSERT INTO week15.inventory_snapshot
                    (goods_id, snapshot_date, opening_stock, stock_in, gross_out,
                     return_in, closing_stock, unconstrained_demand, is_stockout)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        row['goods_id'],
                        row['snapshot_date'],
                        row['opening_stock'],
                        row['stock_in'],
                        row['gross_out'],
                        row['return_in'],
                        row['closing_stock'],
                        row['unconstrained_demand'],
                        row['is_stockout'],
                    )
                    for row in data.inventory
                ],
            )
            manifest = data.manifest
            cursor.execute(
                """
                INSERT INTO week15.dataset_manifest
                    (dataset_id, start_date, end_date, train_end_date, random_seed,
                     product_count, expected_rows, status_rule, definition_note)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    manifest['dataset_id'],
                    manifest['start_date'],
                    manifest['end_date'],
                    manifest['train_end_date'],
                    manifest['random_seed'],
                    manifest['product_count'],
                    manifest['expected_rows'],
                    manifest['status_rule'],
                    manifest['definition_note'],
                ),
            )
            cursor.execute('COMMIT TRANSACTION')
        except Exception:
            cursor.execute('ROLLBACK TRANSACTION')
            raise

        for batch in sql_batches(FEATURE_SQL):
            connection.cursor().execute(batch)
        connection.cursor().execute(
            'EXEC week15.usp_build_feature_dataset ?',
            DATASET_ID,
        )

        row_count = connection.cursor().execute(
            'SELECT COUNT(*) FROM week15.feature_dataset WHERE dataset_id = ?',
            DATASET_ID,
        ).fetchone()[0]
        if row_count != data.manifest['expected_rows']:
            raise RuntimeError(
                f'特征数据集应为 {data.manifest["expected_rows"]} 行，实际 {row_count} 行。'
            )
    finally:
        connection.close()
    return data


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='生成第 15 周合成业务与每日特征数据。')
    parser.add_argument('--server', default='localhost', help='SQL Server 实例')
    parser.add_argument(
        '--database',
        default='ShiguangBookstoreWeek15',
        help='名称必须包含 Week15 的独立实验库',
    )
    parser.add_argument('--driver', default=None, help='ODBC Driver 17/18 名称')
    parser.add_argument(
        '--reset',
        action='store_true',
        help='仅清理指定 Week15 实验库中的 week15 数据后重建',
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        driver = choose_driver(args.driver)
        data = load_data(args.server, args.database, driver, args.reset)
    except Exception as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1
    print(json.dumps({
        'status': 'ok',
        'database': args.database,
        'dataset_id': DATASET_ID,
        'date_range': [str(START_DATE), str(END_DATE)],
        'train_test_boundary': str(TRAIN_END_DATE),
        'random_seed': RANDOM_SEED,
        'source_rows': data.counts(),
        'feature_rows': data.manifest['expected_rows'],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
