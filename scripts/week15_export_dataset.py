"""导出第 15 周完整、训练和测试 CSV，并执行独立质量核对。

数据从 SQL Server 的 week15.feature_dataset 读取。脚本逐项比较特征表与
源销售、退货、日历和库存快照，检查窗口特征只引用目标日之前的数据，
最后生成 SHA-256 清单和质量报告。
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from week15_generate_sales import (
    DATASET_ID,
    ROOT,
    choose_driver,
    connect,
)

DEFAULT_OUTPUT = ROOT / 'db' / 'results' / 'week-15'
FULL_FILE = 'full_dataset.csv'
TRAIN_FILE = 'train.csv'
TEST_FILE = 'test.csv'
REPORT_FILE = 'quality-report.json'
MANIFEST_FILE = 'manifest.json'

COLUMNS = (
    'dataset_id',
    'goods_id',
    'sales_date',
    'gross_units',
    'return_units',
    'net_units',
    'sale_count',
    'day_of_week',
    'day_type',
    'is_weekend',
    'is_holiday',
    'holiday_name',
    'is_makeup_workday',
    'closing_stock',
    'is_stockout',
    'lag_1_net_units',
    'rolling_7_net_units',
    'rolling_7_stockout_days',
    'split',
)


def normalized(value: Any) -> str:
    if value is None:
        return ''
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, datetime):
        return value.isoformat(sep=' ')
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return format(value, 'f')
    return str(value)


def fetch_dicts(cursor, sql: str, *parameters: Any) -> list[dict[str, str]]:
    cursor.execute(sql, *parameters)
    names = [column[0] for column in cursor.description]
    return [
        {name: normalized(value) for name, value in zip(names, row)}
        for row in cursor.fetchall()
    ]


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as handle:
        for block in iter(lambda: handle.read(65536), b''):
            digest.update(block)
    return digest.hexdigest()


def write_csv(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def check(name: str, passed: bool, expected: Any, actual: Any) -> dict[str, Any]:
    return {
        'name': name,
        'passed': bool(passed),
        'expected': expected,
        'actual': actual,
    }


def mean(values: list[int]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def load_database(server: str, database: str, driver: str) -> dict[str, Any]:
    connection = connect(server, database, driver)
    try:
        cursor = connection.cursor()
        manifest_rows = fetch_dicts(
            cursor,
            """
            SELECT dataset_id, start_date, end_date, train_end_date, random_seed,
                   product_count, expected_rows, status_rule, definition_note
            FROM week15.dataset_manifest
            WHERE dataset_id = ?
            """,
            DATASET_ID,
        )
        if len(manifest_rows) != 1:
            raise RuntimeError('week15.dataset_manifest 中必须恰有一条数据集记录。')

        selected = ', '.join(COLUMNS)
        rows = fetch_dicts(
            cursor,
            f"""
            SELECT {selected}
            FROM week15.feature_dataset
            WHERE dataset_id = ?
            ORDER BY goods_id, sales_date
            """,
            DATASET_ID,
        )
        sources = {
            'goods': fetch_dicts(
                cursor,
                """
                SELECT id, category, name, on_shelf, price, launch_date
                FROM week15.goods
                ORDER BY id
                """,
            ),
            'calendar': fetch_dicts(
                cursor,
                """
                SELECT calendar_date, day_of_week, day_type, is_weekend, is_holiday,
                       holiday_name, is_makeup_workday
                FROM week15.calendar_day
                ORDER BY calendar_date
                """,
            ),
            'sales': fetch_dicts(
                cursor,
                """
                SELECT CAST(s.sold_at AS DATE) AS sales_date, si.goods_id,
                       SUM(si.quantity) AS units, COUNT(DISTINCT s.id) AS sale_count
                FROM week15.sale AS s
                JOIN week15.sale_item AS si ON si.sale_id = s.id
                GROUP BY CAST(s.sold_at AS DATE), si.goods_id
                """,
            ),
            'returns': fetch_dicts(
                cursor,
                """
                SELECT CAST(r.handled_at AS DATE) AS sales_date, si.goods_id,
                       SUM(ri.quantity) AS units
                FROM week15.goods_return AS r
                JOIN week15.goods_return_item AS ri ON ri.return_id = r.id
                JOIN week15.sale_item AS si ON si.id = ri.sale_item_id
                GROUP BY CAST(r.handled_at AS DATE), si.goods_id
                """,
            ),
            'inventory': fetch_dicts(
                cursor,
                """
                SELECT goods_id, snapshot_date, opening_stock, stock_in, return_in,
                       gross_out, closing_stock, unconstrained_demand, is_stockout
                FROM week15.inventory_snapshot
                ORDER BY goods_id, snapshot_date
                """,
            ),
            'sale_status': fetch_dicts(
                cursor,
                """
                SELECT s.id, s.status, si.quantity,
                       COALESCE(SUM(ri.quantity), 0) AS returned_quantity
                FROM week15.sale AS s
                JOIN week15.sale_item AS si ON si.sale_id = s.id
                LEFT JOIN week15.goods_return AS r ON r.sale_id = s.id
                LEFT JOIN week15.goods_return_item AS ri ON ri.return_id = r.id
                GROUP BY s.id, s.status, si.quantity
                ORDER BY s.id
                """,
            ),
            'return_items': fetch_dicts(
                cursor,
                """
                SELECT si.id AS sale_item_id, si.quantity AS sold_quantity,
                       SUM(ri.quantity) AS returned_quantity
                FROM week15.sale_item AS si
                LEFT JOIN week15.goods_return_item AS ri ON ri.sale_item_id = si.id
                GROUP BY si.id, si.quantity
                ORDER BY si.id
                """,
            ),
            'counts': fetch_dicts(
                cursor,
                """
                SELECT
                    (SELECT COUNT(*) FROM week15.goods) AS goods,
                    (SELECT COUNT(*) FROM week15.sale) AS sales,
                    (SELECT COUNT(*) FROM week15.sale_item) AS sale_items,
                    (SELECT COUNT(*) FROM week15.goods_return) AS returns,
                    (SELECT COUNT(*) FROM week15.goods_return_item) AS return_items,
                    (SELECT COUNT(*) FROM week15.inventory_snapshot) AS inventory_snapshots
                """,
            )[0],
            'environment': fetch_dicts(
                cursor,
                """
                SELECT DB_NAME() AS database_name,
                       CAST(SERVERPROPERTY('ProductVersion') AS NVARCHAR(30)) AS sql_server_version
                """,
            )[0],
        }
    finally:
        connection.close()

    return {'manifest': manifest_rows[0], 'rows': rows, 'sources': sources}


def evaluate(database_data: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    manifest = database_data['manifest']
    rows = database_data['rows']
    sources = database_data['sources']
    checks: list[dict[str, Any]] = []

    start = date.fromisoformat(manifest['start_date'])
    end = date.fromisoformat(manifest['end_date'])
    train_end = date.fromisoformat(manifest['train_end_date'])
    expected_dates = {
        (start + timedelta(days=offset)).isoformat()
        for offset in range((end - start).days + 1)
    }
    product_ids = {str(product['id']) for product in sources['goods'] if product['on_shelf'] == '1'}
    expected_rows = len(product_ids) * len(expected_dates)
    row_keys = [(row['goods_id'], row['sales_date']) for row in rows]
    rows_by_product: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        rows_by_product[row['goods_id']].append(row)

    checks.append(check(
        'dataset_manifest_counts_match',
        int(manifest['product_count']) == len(product_ids)
        and int(manifest['expected_rows']) == expected_rows
        and len(expected_dates) == 90,
        {'products': len(product_ids), 'dates': 90, 'rows': expected_rows},
        {
            'products': int(manifest['product_count']),
            'dates': len(expected_dates),
            'rows': int(manifest['expected_rows']),
        },
    ))
    checks.append(check('row_count', len(rows) == expected_rows, expected_rows, len(rows)))
    checks.append(check(
        'product_date_unique',
        len(row_keys) == len(set(row_keys)),
        len(row_keys),
        len(set(row_keys)),
    ))
    checks.append(check(
        'complete_product_date_grid',
        set(rows_by_product) == product_ids
        and all(
            {row['sales_date'] for row in product_rows} == expected_dates
            for product_rows in rows_by_product.values()
        ),
        expected_rows,
        sum(len(product_rows) for product_rows in rows_by_product.values()),
    ))
    required = (
        'dataset_id', 'goods_id', 'sales_date', 'gross_units', 'return_units',
        'net_units', 'sale_count', 'day_of_week', 'day_type', 'is_weekend',
        'is_holiday', 'closing_stock', 'is_stockout', 'split',
    )
    checks.append(check(
        'required_fields_present',
        all(all(row[field] != '' for field in required) for row in rows),
        len(rows) * len(required),
        sum(all(row[field] != '' for field in required) for row in rows) * len(required),
    ))
    checks.append(check(
        'net_units_equation',
        all(
            int(row['net_units']) == int(row['gross_units']) - int(row['return_units'])
            for row in rows
        ),
        len(rows),
        sum(
            int(row['net_units']) == int(row['gross_units']) - int(row['return_units'])
            for row in rows
        ),
    ))
    no_transaction = [row for row in rows if int(row['gross_units']) == 0 and int(row['return_units']) == 0]
    checks.append(check(
        'no_transaction_days_are_zero',
        all(int(row['net_units']) == 0 for row in no_transaction),
        len(no_transaction),
        sum(int(row['net_units']) == 0 for row in no_transaction),
    ))
    checks.append(check(
        'first_60_dates_are_train_rest_are_test',
        all(
            row['split'] == ('train' if date.fromisoformat(row['sales_date']) <= train_end else 'test')
            for row in rows
        ),
        len(rows),
        sum(
            row['split'] == ('train' if date.fromisoformat(row['sales_date']) <= train_end else 'test')
            for row in rows
        ),
    ))

    train_dates = {row['sales_date'] for row in rows if row['split'] == 'train'}
    test_dates = {row['sales_date'] for row in rows if row['split'] == 'test'}
    checks.append(check(
        'split_dates_are_disjoint_and_contiguous',
        len(train_dates) == 60 and len(test_dates) == 30 and not (train_dates & test_dates),
        {'train_dates': 60, 'test_dates': 30, 'overlap': 0},
        {
            'train_dates': len(train_dates),
            'test_dates': len(test_dates),
            'overlap': len(train_dates & test_dates),
        },
    ))

    # 逐项对照数据库聚合结果，不只检查特征表自身的算术关系。
    actual_sales = {
        (row['goods_id'], row['sales_date']): (int(row['units']), int(row['sale_count']))
        for row in sources['sales']
    }
    actual_returns = {
        (row['goods_id'], row['sales_date']): int(row['units'])
        for row in sources['returns']
    }
    actual_inventory = {
        (row['goods_id'], row['snapshot_date']): row
        for row in sources['inventory']
    }
    source_mismatches = 0
    inventory_mismatches = 0
    for row in rows:
        key = (row['goods_id'], row['sales_date'])
        expected_sale = actual_sales.get(key, (0, 0))
        expected_return = actual_returns.get(key, 0)
        source_mismatches += (
            int(row['gross_units']) != expected_sale[0]
            or int(row['sale_count']) != expected_sale[1]
            or int(row['return_units']) != expected_return
        )
        inventory = actual_inventory[key]
        inventory_mismatches += (
            int(row['closing_stock']) != int(inventory['closing_stock'])
            or int(row['is_stockout']) != int(inventory['is_stockout'])
        )
    checks.append(check(
        'feature_sales_and_returns_match_source',
        source_mismatches == 0,
        0,
        source_mismatches,
    ))
    checks.append(check(
        'feature_inventory_matches_source',
        inventory_mismatches == 0,
        0,
        inventory_mismatches,
    ))

    # 历史特征必须由目标日之前的记录计算。
    history_mismatches = 0
    for product_rows in rows_by_product.values():
        for index, row in enumerate(product_rows):
            expected_lag = product_rows[index - 1]['net_units'] if index >= 1 else ''
            history_mismatches += row['lag_1_net_units'] != expected_lag
            if index >= 7:
                prior = product_rows[index - 7:index]
                expected_average = Decimal(
                    sum(int(item['net_units']) for item in prior)
                ) / Decimal(7)
                actual_average = Decimal(row['rolling_7_net_units'])
                expected_stockout_days = sum(int(item['is_stockout']) for item in prior)
                history_mismatches += abs(actual_average - expected_average) > Decimal('0.00005')
                history_mismatches += int(row['rolling_7_stockout_days']) != expected_stockout_days
            else:
                history_mismatches += row['rolling_7_net_units'] != ''
                history_mismatches += row['rolling_7_stockout_days'] != ''
    checks.append(check(
        'history_features_use_only_prior_days',
        history_mismatches == 0,
        0,
        history_mismatches,
    ))

    # 退货不能超过原明细数量；当前状态必须与累计退货量一致。
    over_returned = sum(
        int(row['returned_quantity'] or 0) > int(row['sold_quantity'])
        for row in sources['return_items']
    )
    checks.append(check('returns_do_not_exceed_original_quantity', over_returned == 0, 0, over_returned))
    bad_status = sum(
        (
            int(row['returned_quantity']) == 0 and row['status'] != '已付'
        ) or (
            0 < int(row['returned_quantity']) < int(row['quantity']) and row['status'] != '部分退款'
        ) or (
            int(row['returned_quantity']) == int(row['quantity']) and row['status'] != '已全退'
        )
        for row in sources['sale_status']
    )
    checks.append(check('sale_status_matches_returns', bad_status == 0, 0, bad_status))

    # 库存跨日衔接和日内守恒。
    inventory_row_mismatches = 0
    inventory_chain_mismatches = 0
    inventory_by_product: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in sources['inventory']:
        inventory_by_product[row['goods_id']].append(row)
    for product_rows in inventory_by_product.values():
        for index, row in enumerate(product_rows):
            expected_closing = (
                int(row['opening_stock'])
                + int(row['stock_in'])
                + int(row['return_in'])
                - int(row['gross_out'])
            )
            inventory_row_mismatches += int(row['closing_stock']) != expected_closing
            if index > 0:
                inventory_chain_mismatches += (
                    int(row['opening_stock']) != int(product_rows[index - 1]['closing_stock'])
                )
    checks.append(check('inventory_daily_equation', inventory_row_mismatches == 0, 0, inventory_row_mismatches))
    checks.append(check('inventory_carries_between_days', inventory_chain_mismatches == 0, 0, inventory_chain_mismatches))

    calendar_types = {row['day_type'] for row in sources['calendar']}
    checks.append(check(
        'calendar_covers_workday_weekend_holiday',
        calendar_types == {'工作日', '周末', '节假日'},
        ['工作日', '周末', '节假日'],
        sorted(calendar_types),
    ))

    totals = {
        'gross_units': sum(int(row['gross_units']) for row in rows),
        'return_units': sum(int(row['return_units']) for row in rows),
        'net_units': sum(int(row['net_units']) for row in rows),
    }
    checks.append(check(
        'total_net_units_equation',
        totals['net_units'] == totals['gross_units'] - totals['return_units'],
        totals['gross_units'] - totals['return_units'],
        totals['net_units'],
    ))

    by_day_type: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        by_day_type[row['day_type']].append(row)
    day_type_summary = {
        name: {
            'rows': len(group),
            'distinct_dates': len({row['sales_date'] for row in group}),
            'average_net_units': mean([int(row['net_units']) for row in group]),
            'gross_units': sum(int(row['gross_units']) for row in group),
            'return_units': sum(int(row['return_units']) for row in group),
        }
        for name, group in sorted(by_day_type.items())
    }
    statuses: dict[str, int] = defaultdict(int)
    for row in sources['sale_status']:
        statuses[row['status']] += 1
    train_rows = [row for row in rows if row['split'] == 'train']
    test_rows = [row for row in rows if row['split'] == 'test']
    summary = {
        'row_count': len(rows),
        'product_count': len(product_ids),
        'calendar_days': len(expected_dates),
        'train_rows': len(train_rows),
        'test_rows': len(test_rows),
        'train_dates': [min(train_dates), max(train_dates)],
        'test_dates': [min(test_dates), max(test_dates)],
        'totals': totals,
        'no_transaction_rows': len(no_transaction),
        'zero_net_rows': sum(int(row['net_units']) == 0 for row in rows),
        'negative_net_rows': sum(int(row['net_units']) < 0 for row in rows),
        'stockout_rows': sum(int(row['is_stockout']) for row in rows),
        'sale_status_counts': dict(sorted(statuses.items())),
        'day_type_summary': day_type_summary,
        'source_counts': sources['counts'],
        'environment': sources['environment'],
    }
    return checks, summary


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description='导出并核对第 15 周销量数据集。')
    parser.add_argument('--server', default='localhost')
    parser.add_argument('--database', default='ShiguangBookstoreWeek15')
    parser.add_argument('--driver', default=None)
    parser.add_argument('--output', default=str(DEFAULT_OUTPUT))
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    output = Path(args.output).resolve()
    try:
        driver = choose_driver(args.driver)
        database_data = load_database(args.server, args.database, driver)
        checks, summary = evaluate(database_data)
        failed = [item for item in checks if not item['passed']]
        if failed:
            raise RuntimeError(f'{len(failed)} 项数据质量检查失败：{failed[0]["name"]}')

        output.mkdir(parents=True, exist_ok=True)
        rows = database_data['rows']
        write_csv(output / FULL_FILE, rows)
        write_csv(output / TRAIN_FILE, [row for row in rows if row['split'] == 'train'])
        write_csv(output / TEST_FILE, [row for row in rows if row['split'] == 'test'])

        files = {}
        for name, row_count in (
            (FULL_FILE, len(rows)),
            (TRAIN_FILE, summary['train_rows']),
            (TEST_FILE, summary['test_rows']),
        ):
            path = output / name
            files[name] = {
                'rows': row_count,
                'bytes': path.stat().st_size,
                'sha256': sha256_file(path),
            }

        report = {
            'dataset_id': DATASET_ID,
            'checks_passed': len(checks),
            'checks_failed': 0,
            'checks': checks,
            'summary': summary,
            'files': files,
        }
        manifest = database_data['manifest']
        product_ids = sorted(
            {
                str(product['id'])
                for product in database_data['sources']['goods']
                if product['on_shelf'] == '1'
            },
            key=int,
        )
        data_manifest = {
            'dataset_id': DATASET_ID,
            'prediction_target': '下一日历日商品净售出件数',
            'sales_unit': '件',
            'grain': 'one row per goods_id and sales_date',
            'date_range': [manifest['start_date'], manifest['end_date']],
            'calendar_days': 90,
            'train_date_range': summary['train_dates'],
            'test_date_range': summary['test_dates'],
            'split_rule': '目标日期较早的 60 天为 train，最后 30 天为 test，不随机打乱',
            'random_seed': int(manifest['random_seed']),
            'status_rule': manifest['status_rule'],
            'sales_definition': manifest['definition_note'],
            'product_scope': product_ids,
            'columns': list(COLUMNS),
            'feature_timing': {
                'calendar': '目标日期 D 的日历类型可由历法预先知道',
                'lag_1_net_units': 'D-1 日净销量',
                'rolling_7_net_units': 'D-7 至 D-1 日净销量平均值；不足 7 日为 NULL',
                'rolling_7_stockout_days': 'D-7 至 D-1 日缺货标记之和；不足 7 日为 NULL',
                'closing_stock': 'D 日日末库存，仅供核对，不是预测 D 日销量的输入',
            },
            'files': files,
        }
        (output / REPORT_FILE).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
            newline='\n',
        )
        (output / MANIFEST_FILE).write_text(
            json.dumps(data_manifest, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
            newline='\n',
        )
    except Exception as error:
        print(f'ERROR: {error}', file=sys.stderr)
        return 1

    print(json.dumps({
        'status': 'ok',
        'output': str(output),
        'checks_passed': len(checks),
        'row_count': summary['row_count'],
        'train_rows': summary['train_rows'],
        'test_rows': summary['test_rows'],
        'files': files,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
