"""第 17 周：在独立验收副本中构造预测样例批次与主数据。

不连接也不修改源经营库；不调用固定库名为 ShiguangBookstoreWeek15 的第 16 周
运行入口。复用第 15 周固定种子生成的数据，按副本中调整后的末日库存重算次日
预测，写回 week16.prediction_run / prediction_result，并把 101—106 写入
dbo.book / dbo.toy / dbo.goods；同时构造用于选批排除验证的负例批次。
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import defaultdict
from contextlib import closing
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import pyodbc

from week15_export_dataset import COLUMNS, fetch_dicts, sha256_file, write_csv

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SERVER = r'localhost\SQLEXPRESS'
DEFAULT_OUTPUT = ROOT / 'db' / 'results' / 'week-17' / 'sample'
DATASET_ID = 'week15-sales-v1'
START_DATE = date(2026, 9, 17)
END_DATE = date(2026, 12, 15)
TRAIN_END_DATE = date(2026, 11, 15)
TARGET_DATE = date(2026, 12, 16)
ADJUST_GOODS_ID = 105
ADJUST_CLOSING_STOCK = 5
SAMPLE_GOODS = (101, 102, 103, 104, 105, 106)
FEATURES = ('is_weekend', 'is_holiday', 'lag_1_net_units', 'rolling_7_net_units')
MODEL_NAME = 'LinearRegression pure-python OLS (week17 sample)'
EMPLOYEE_INVENTORY = '13800000002'

BOOKS = {
    101: ('9780000000101', '拾光书店编写组', '拾光出版社', 320),
    102: ('9780000000102', '拾光书店编写组', '拾光出版社', 288),
    103: ('9780000000103', '拾光书店编写组', '拾光出版社', 48),
    104: ('9780000000104', '拾光书店编写组', '拾光出版社', 256),
}
TOYS = {
    105: ('SGW17105', 'A5 笔记本（样例）'),
    106: ('SGW17106', '金属书签（样例）'),
}


def choose_driver(requested: str | None = None) -> str:
    drivers = list(pyodbc.drivers())
    if requested:
        if requested not in drivers:
            raise RuntimeError(f'未安装 ODBC 驱动：{requested}')
        return requested
    for preferred in ('ODBC Driver 18 for SQL Server', 'ODBC Driver 17 for SQL Server'):
        if preferred in drivers:
            return preferred
    raise RuntimeError('需要 ODBC Driver 17 或 18 for SQL Server。')


def connect(server: str, database: str, driver: str) -> pyodbc.Connection:
    connection_string = (
        f'DRIVER={{{driver}}};SERVER={server};DATABASE={database};'
        'Trusted_Connection=yes;TrustServerCertificate=yes;Encrypt=no;'
    )
    return pyodbc.connect(connection_string, autocommit=True, timeout=5)


def mean(values: list[int]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def solve_ols(x_rows: list[list[float]], y_values: list[int]) -> list[float]:
    """带截距的普通最小二乘；高斯消元解 5x5 正规方程（纯 Python，可复现）。"""
    size = 5
    matrix = [[0.0] * (size + 1) for _ in range(size)]
    for row, target in zip(x_rows, y_values, strict=True):
        vector = [1.0, *row]
        for i in range(size):
            for j in range(size):
                matrix[i][j] += vector[i] * vector[j]
            matrix[i][size] += vector[i] * target
    for i in range(size):
        pivot = max(range(i, size), key=lambda k: abs(matrix[k][i]))
        if abs(matrix[pivot][i]) < 1e-12:
            raise RuntimeError('线性回归训练矩阵奇异，无法预测。')
        matrix[i], matrix[pivot] = matrix[pivot], matrix[i]
        for r in range(i + 1, size):
            factor = matrix[r][i] / matrix[i][i]
            for c in range(i, size + 1):
                matrix[r][c] -= factor * matrix[i][c]
    coefficients = [0.0] * size
    for i in range(size - 1, -1, -1):
        coefficients[i] = (
            matrix[i][size] - sum(matrix[i][j] * coefficients[j] for j in range(i + 1, size))
        ) / matrix[i][i]
    return coefficients


def validate_histories(rows: list[dict[str, str]], goods_ids: set[int]) -> dict[int, list[dict[str, str]]]:
    groups: dict[int, list[dict[str, str]]] = {gid: [] for gid in goods_ids}
    for row in rows:
        gid = int(row['goods_id'])
        if gid not in groups:
            raise RuntimeError(f'feature_dataset 出现未知商品 goods_id={gid}')
        groups[gid].append(row)
    expected_dates = [START_DATE + timedelta(days=i) for i in range((END_DATE - START_DATE).days + 1)]
    for gid, group in groups.items():
        if len(group) != 90:
            raise RuntimeError(f'商品 {gid} 历史行数应为 90，实际 {len(group)}')
        for index, (row, expected) in enumerate(zip(group, expected_dates)):
            if row['sales_date'] != expected.isoformat():
                raise RuntimeError(f'商品 {gid} 日期缺失或乱序：{row["sales_date"]} != {expected}')
            required = ['net_units', 'closing_stock', 'is_weekend', 'is_holiday']
            if index:
                required.append('lag_1_net_units')
            if index >= 7:
                required.append('rolling_7_net_units')
            if any(row[key] == '' for key in required):
                raise RuntimeError(f'商品 {gid} {expected} 缺少特征值')
            if row['split'] != ('train' if expected <= TRAIN_END_DATE else 'test'):
                raise RuntimeError(f'商品 {gid} {expected} 划分标记错误')
            if index and row['lag_1_net_units'] != group[index - 1]['net_units']:
                raise RuntimeError(f'商品 {gid} {expected} 滞后特征与上一日不一致')
            if index >= 7:
                expected_window = str(mean([int(r['net_units']) for r in group[index - 7:index]]))
                actual_window = Decimal(row['rolling_7_net_units']).quantize(Decimal('0.0001'))
                if actual_window != Decimal(expected_window):
                    raise RuntimeError(f'商品 {gid} {expected} 7 日滚动均值不一致')
    return groups


def forecast_group(group: list[dict[str, str]], target: tuple[int, int]) -> dict[str, Any]:
    train = group[7:]
    x_rows = [[float(row[key]) for key in FEATURES] for row in train]
    y_values = [int(row['net_units']) for row in train]
    coefficients = solve_ols(x_rows, y_values)
    last = group[-1]
    avg_7 = mean([int(row['net_units']) for row in group[-7:]])
    x_target = [float(target[0]), float(target[1]), float(int(last['net_units'])), avg_7]
    raw = coefficients[0] + sum(w * x for w, x in zip(coefficients[1:], x_target, strict=True))
    prediction = max(0.0, raw)
    forecast_units = math.ceil(prediction)
    safety_stock = math.ceil(max(0.0, avg_7))
    current_stock = int(last['closing_stock'])
    suggested_units = max(0, forecast_units + safety_stock - current_stock)
    return dict(
        goods_id=int(last['goods_id']),
        raw_prediction=raw,
        prediction=prediction,
        forecast_units=forecast_units,
        avg_7=Decimal(str(avg_7)).quantize(Decimal('0.0001')),
        stock_date=last['sales_date'],
        current_stock=current_stock,
        safety_stock=safety_stock,
        suggested_units=suggested_units,
    )


def write_dict_csv(path: Path, rows: list[dict[str, str]]) -> None:
    if not rows:
        raise RuntimeError(f'没有可写入 {path.name} 的行')
    with path.open('w', encoding='utf8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def insert_run(
    cursor: pyodbc.Cursor,
    *,
    status: str,
    finished_at: datetime,
    prediction_date: date,
    input_sha256: str | None,
    failure_reason: str | None = None,
) -> int:
    cursor.execute(
        """
        INSERT week16.prediction_run
        (started_at,finished_at,status,dataset_id,input_sha256,prediction_date,
         train_start,train_end,test_start,test_end,refit_start,refit_end,
         model_name,features,safety_rule,failure_reason)
        OUTPUT inserted.run_id
        VALUES (DATEADD(second,-1,SYSDATETIME()),?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        finished_at, status, DATASET_ID, input_sha256, prediction_date,
        date(2026, 9, 24), date(2026, 11, 15), date(2026, 11, 16), date(2026, 12, 15),
        date(2026, 9, 24), date(2026, 12, 15), MODEL_NAME, ','.join(FEATURES),
        'ceil(max(0,avg_7))', failure_reason,
    )
    return int(cursor.fetchone()[0])


def clone_results(cursor: pyodbc.Cursor, source_run_id: int, target_run_id: int,
                  goods_ids: tuple[int, ...] | None = None) -> None:
    filter_sql = ''
    params: list[Any] = [target_run_id, source_run_id]
    if goods_ids is not None:
        placeholders = ','.join('?' for _ in goods_ids)
        filter_sql = f' AND goods_id IN ({placeholders})'
        params.extend(goods_ids)
    cursor.execute(
        f"""
        INSERT week16.prediction_result
        (run_id,goods_id,raw_prediction,prediction,forecast_units,avg_7,
         stock_date,current_stock,safety_stock,suggested_units)
        SELECT ?,goods_id,raw_prediction,prediction,forecast_units,avg_7,
               stock_date,current_stock,safety_stock,suggested_units
        FROM week16.prediction_result WHERE run_id=?{filter_sql}
        """,
        *params,
    )


def seed_goods(cursor: pyodbc.Cursor, week15_goods: list[dict[str, Any]],
               current_stocks: dict[int, int]) -> None:
    existing = cursor.execute(
        'SELECT id FROM dbo.goods WHERE id BETWEEN 101 AND 106'
    ).fetchall()
    if existing:
        raise RuntimeError('验收副本 dbo.goods 已存在 101—106，拒绝重复写入商品种子。')
    cursor.execute('SET IDENTITY_INSERT dbo.goods ON;')
    for row in week15_goods:
        gid = int(row['id'])
        if gid in BOOKS:
            isbn, author, publisher, pages = BOOKS[gid]
            cursor.execute(
                """
                IF NOT EXISTS (SELECT 1 FROM dbo.book WHERE isbn=?)
                    INSERT dbo.book(isbn,author,publisher,page_count) VALUES (?,?,?,?)
                """,
                isbn, isbn, author, publisher, pages,
            )
        if gid in TOYS:
            code, spec = TOYS[gid]
            cursor.execute(
                """
                IF NOT EXISTS (SELECT 1 FROM dbo.toy WHERE inner_code=?)
                    INSERT dbo.toy(inner_code,spec) VALUES (?,?)
                """,
                code, code, spec,
            )
        cursor.execute(
            """
            INSERT dbo.goods(id,category,name,book_isbn,toy_code,on_shelf,price,
                             stock_total,reserved_qty,created_by)
            VALUES (?,?,?,?,?,?,?,?,0,?)
            """,
            gid, row['category'], row['name'], BOOKS[gid][0] if gid in BOOKS else None,
            TOYS[gid][0] if gid in TOYS else None, bool(row['on_shelf']),
            Decimal(str(row['price'])), current_stocks[gid], EMPLOYEE_INVENTORY,
        )
    cursor.execute('SET IDENTITY_INSERT dbo.goods OFF;')
    # 仅验收副本使用的占位凭据记录：使 api.usp_require_employee 能校验库管会话。
    cursor.execute(
        """
        IF NOT EXISTS (SELECT 1 FROM auth.employee_credential WHERE employee_phone=?)
            INSERT auth.employee_credential(employee_phone,password_hash,enabled,session_version)
            VALUES (?,?,1,1)
        """,
        EMPLOYEE_INVENTORY, EMPLOYEE_INVENTORY, 'week17-verify-placeholder-password-hash',
    )


def build(server: str, database: str, driver: str, output_dir: Path) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    with closing(connect(server, database, driver)) as conn:
        connection = conn
        cursor = connection.cursor()
        target_row = cursor.execute(
            'SELECT is_weekend,is_holiday FROM week16.prediction_calendar WHERE calendar_date=?',
            TARGET_DATE,
        ).fetchone()
        if target_row is None:
            raise RuntimeError(f'缺少 {TARGET_DATE} 的预测日历记录。')
        target = (int(target_row[0]), int(target_row[1]))
        existing_runs = cursor.execute('SELECT COUNT(*) FROM week16.prediction_run').fetchone()[0]
        if existing_runs:
            raise RuntimeError('验收副本已含预测批次；请重新执行 prepare 构建全新副本。')

        week15_goods = [
            dict(zip(('id', 'category', 'name', 'on_shelf', 'price'), row))
            for row in cursor.execute(
                'SELECT id,category,name,on_shelf,price FROM week15.goods ORDER BY id'
            ).fetchall()
        ]
        goods_ids = {int(row['id']) for row in week15_goods}
        if goods_ids != set(SAMPLE_GOODS):
            raise RuntimeError(f'week15.goods 商品集合应为 101—106，实际 {sorted(goods_ids)}')

        original_stock = cursor.execute(
            """
            SELECT closing_stock FROM week15.feature_dataset
            WHERE dataset_id=? AND goods_id=? AND sales_date=?
            """,
            DATASET_ID, ADJUST_GOODS_ID, END_DATE,
        ).fetchone()
        if original_stock is None or int(original_stock[0]) != 39:
            raise RuntimeError('验收副本商品 105 末日库存不是预期的 39，拒绝修改。')
        cursor.execute(
            """
            UPDATE week15.feature_dataset SET closing_stock=?
            WHERE dataset_id=? AND goods_id=? AND sales_date=?
            """,
            ADJUST_CLOSING_STOCK, DATASET_ID, ADJUST_GOODS_ID, END_DATE,
        )

        columns = ', '.join(COLUMNS)
        rows = fetch_dicts(
            cursor,
            f"""
            SELECT {columns} FROM week15.feature_dataset
            WHERE dataset_id=? ORDER BY goods_id, sales_date
            """,
            DATASET_ID,
        )
        groups = validate_histories(rows, goods_ids)
        input_csv = output_dir / 'input.csv'
        write_csv(input_csv, rows)
        digest = sha256_file(input_csv)
        input_meta = {
            'dataset_id': DATASET_ID,
            'goods_ids': sorted(goods_ids),
            'rows': len(rows),
            'date_range': [START_DATE.isoformat(), END_DATE.isoformat()],
            'target_date': TARGET_DATE.isoformat(),
            'target_calendar': {'is_weekend': target[0], 'is_holiday': target[1]},
            'adjusted_goods': {'goods_id': ADJUST_GOODS_ID, 'sales_date': END_DATE.isoformat(),
                               'closing_stock_from': 39, 'closing_stock_to': ADJUST_CLOSING_STOCK},
            'input_sha256': digest,
            'model_name': MODEL_NAME,
            'features': list(FEATURES),
        }
        (output_dir / 'input.json').write_text(
            json.dumps(input_meta, ensure_ascii=False, indent=2) + '\n', encoding='utf8'
        )

        results = [forecast_group(groups[gid], target) for gid in sorted(groups)]
        by_goods = {row['goods_id']: row for row in results}
        sample_105 = by_goods[ADJUST_GOODS_ID]
        if (sample_105['forecast_units'], sample_105['safety_stock'],
                sample_105['current_stock'], sample_105['suggested_units']) != (6, 8, 5, 9):
            raise RuntimeError(
                '样例预测结果与预期不符：goods=105 应为 forecast=6,safety=8,current=5,suggested=9；'
                f"实际 {sample_105}"
            )
        for gid, row in by_goods.items():
            if gid != ADJUST_GOODS_ID and row['suggested_units'] != 0:
                raise RuntimeError(f'样例中除 105 外商品 {gid} 建议量应为 0，实际 {row["suggested_units"]}')

        # 样例批次：先建 RUNNING，结果与 SUCCESS 状态在同一事务提交。
        try:
            cursor.execute('BEGIN TRANSACTION')
            cursor.execute(
                """
                INSERT week16.prediction_run
                (dataset_id,input_sha256,prediction_date,train_start,train_end,test_start,test_end,
                 refit_start,refit_end,model_name,features,safety_rule)
                OUTPUT inserted.run_id
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                DATASET_ID, digest, TARGET_DATE,
                date(2026, 9, 24), date(2026, 11, 15), date(2026, 11, 16), date(2026, 12, 15),
                date(2026, 9, 24), date(2026, 12, 15), MODEL_NAME, ','.join(FEATURES),
                'ceil(max(0,avg_7))',
            )
            sample_run_id = int(cursor.fetchone()[0])
            for row in results:
                cursor.execute(
                    """
                    INSERT week16.prediction_result
                    (run_id,goods_id,raw_prediction,prediction,forecast_units,avg_7,
                     stock_date,current_stock,safety_stock,suggested_units)
                    VALUES (?,?,?,?,?,?,?,?,?,?)
                    """,
                    sample_run_id, row['goods_id'], row['raw_prediction'], row['prediction'],
                    row['forecast_units'], row['avg_7'], row['stock_date'],
                    row['current_stock'], row['safety_stock'], row['suggested_units'],
                )
            cursor.execute(
                "UPDATE week16.prediction_run SET status='SUCCESS',finished_at=SYSUTCDATETIME() WHERE run_id=?",
                sample_run_id,
            )
            sample_finished = cursor.execute(
                'SELECT finished_at FROM week16.prediction_run WHERE run_id=?', sample_run_id
            ).fetchone()[0]
            seed_goods(cursor, week15_goods,
                       {row['goods_id']: row['current_stock'] for row in results})

            older_run_id = insert_run(
                cursor, status='SUCCESS', finished_at=sample_finished - timedelta(seconds=30),
                prediction_date=TARGET_DATE, input_sha256=digest,
            )
            clone_results(cursor, sample_run_id, older_run_id)

            wrong_date_run_id = insert_run(
                cursor, status='SUCCESS', finished_at=sample_finished + timedelta(seconds=10),
                prediction_date=date(2026, 12, 18), input_sha256=digest,
            )
            clone_results(cursor, sample_run_id, wrong_date_run_id)

            incomplete_run_id = insert_run(
                cursor, status='SUCCESS', finished_at=sample_finished + timedelta(seconds=20),
                prediction_date=TARGET_DATE, input_sha256=digest,
            )
            clone_results(cursor, sample_run_id, incomplete_run_id, goods_ids=(101, 102, 103, 104, 105))

            failed_run_id = insert_run(
                cursor, status='FAILED', finished_at=sample_finished + timedelta(seconds=30),
                prediction_date=TARGET_DATE, input_sha256=None,
                failure_reason='模拟失败批次：供 Week17 选批排除验证',
            )
            selection = cursor.execute(
                'SELECT run_id FROM week17.fn_latest_valid_run(?)', TARGET_DATE
            ).fetchone()
            if selection is None or int(selection[0]) != sample_run_id:
                raise RuntimeError('选批函数未返回样例新批次。')
            cursor.execute('COMMIT TRANSACTION')
        except Exception:
            cursor.execute('IF @@TRANCOUNT>0 ROLLBACK TRANSACTION')
            raise

        run_rows = fetch_dicts(cursor, 'SELECT * FROM week16.prediction_run ORDER BY run_id')
        result_rows = fetch_dicts(
            cursor, 'SELECT * FROM week16.prediction_result WHERE run_id=? ORDER BY goods_id', sample_run_id
        )
        write_dict_csv(output_dir / 'prediction_run.csv', run_rows)
        write_dict_csv(output_dir / 'prediction_result.csv', result_rows)
        now = datetime.now().astimezone().replace(tzinfo=None)
        sample_meta = {
            'sample_run_id': sample_run_id,
            'sample_finished_at': sample_finished.isoformat(),
            'prediction_date': TARGET_DATE.isoformat(),
            'selection_run_id': int(selection[0]),
            'fixtures': {
                'older_valid_run_id': older_run_id,
                'wrong_date_run_id': wrong_date_run_id,
                'incomplete_run_id': incomplete_run_id,
                'failed_run_id': failed_run_id,
            },
            'goods_current_stock': {str(gid): by_goods[gid]['current_stock'] for gid in sorted(by_goods)},
            'goods_suggested_units': {str(gid): by_goods[gid]['suggested_units'] for gid in sorted(by_goods)},
            'input_sha256': digest,
            'generated_at': now.isoformat(),
        }
        (output_dir / 'sample.json').write_text(
            json.dumps(sample_meta, ensure_ascii=False, indent=2) + '\n', encoding='utf8'
        )
        return sample_meta


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--server', default=DEFAULT_SERVER)
    parser.add_argument('--database', default='ShiguangBookstoreWeek7Week15Verify')
    parser.add_argument('--driver', default=None)
    parser.add_argument('--output-dir', default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    try:
        driver = choose_driver(args.driver)
        meta = build(args.server, args.database, driver, Path(args.output_dir))
    except Exception as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(meta, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
