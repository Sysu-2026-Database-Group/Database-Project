"""第 16 周：固定实验库，逐商品回测和次日补货建议。"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from contextlib import closing
from datetime import date, timedelta
from typing import NamedTuple
from math import ceil
from pathlib import Path
from statistics import mean

import pyodbc
import sklearn
from sklearn.linear_model import LinearRegression

from week15_export_dataset import evaluate, fetch_dicts, load_database, sha256_file, write_csv
from week15_generate_sales import (
    DATASET_ID, END_DATE, PRODUCTS, START_DATE, TRAIN_END_DATE, build_calendar,
    choose_driver, connect,
)

DB = 'ShiguangBookstoreWeek15'
OUT = Path(__file__).resolve().parents[1] / 'db/results/week-16'
DAY = timedelta(days=1)
TARGET = END_DATE + DAY
FEATURES = ('is_weekend', 'is_holiday', 'lag_1_net_units', 'rolling_7_net_units')
Row = dict[str, str]
Record = dict[str, str | int | float]


class LabError(Exception):
    """仅包含可以写入实验记录的诊断。"""


def advice(raw: float, avg: float, stock: int) -> tuple[float, int, int, int]:
    prediction = max(0.0, raw)
    units = ceil(prediction)
    safety = ceil(max(0.0, avg))
    return prediction, units, safety, max(0, units + safety - stock)


def histories(rows: list[Row]) -> dict[int, list[Row]]:
    groups: dict[int, list[Row]] = {p.id: [] for p in PRODUCTS}
    for row in rows:
        gid = int(row['goods_id'])
        if gid not in groups:
            raise LabError(f'unexpected goods_id={gid}')
        groups[gid].append(row)
    for gid, group in groups.items():
        for i, day in enumerate(build_calendar(START_DATE, END_DATE)):
            date = day['calendar_date']
            if i >= len(group) or group[i]['sales_date'] != date.isoformat():
                raise LabError(f'goods={gid} date={date} missing or out of order')
            row = group[i]
            required = ['net_units', 'closing_stock', *FEATURES[:2]]
            if i:
                required.append(FEATURES[2])
            if i >= 7:
                required.append(FEATURES[3])
            if any(not row[k] for k in required) or int(row['closing_stock']) < 0:
                raise LabError(f'goods={gid} date={date} missing feature or invalid stock')
            if row['split'] != ('train' if date <= TRAIN_END_DATE else 'test'):
                raise LabError(f'goods={gid} date={date} invalid split')
            if any(int(row[k]) != day[k] for k in FEATURES[:2]):
                raise LabError(f'goods={gid} date={date} calendar mismatch')
            if i and row[FEATURES[2]] != group[i-1]['net_units']:
                raise LabError(f'goods={gid} date={date} lag mismatch')
            if i >= 7 and float(row[FEATURES[3]]) != recent_mean(group[i-7:i]):
                raise LabError(f'goods={gid} date={date} window mismatch')
        if len(group) != 90:
            raise LabError(f'goods={gid} expected 90 days')
    return groups


def recent_mean(window: list[Row]) -> float:
    return round(mean(int(r['net_units']) for r in window), 4)


def fit(rows: list[Row]) -> LinearRegression:
    x = [[float(r[k]) for k in FEATURES] for r in rows]
    return LinearRegression().fit(x, [int(r['net_units']) for r in rows])


def backtest(rows: list[Row]) -> list[Record]:
    model = fit(rows[7:60])
    tests = rows[60:]
    predictions = model.predict([[float(r[k]) for k in FEATURES] for r in tests])
    output = []
    for row, raw in zip(tests, predictions, strict=True):
        actual = int(row['net_units'])
        baseline = max(0, int(row['lag_1_net_units']))
        value = max(0.0, float(raw))
        output.append(dict(goods_id=row['goods_id'], sales_date=row['sales_date'],
                           actual=actual, raw=float(raw), prediction=value,
                           error=abs(actual-value), baseline=baseline,
                           baseline_error=abs(actual-baseline), is_stockout=row['is_stockout'],
                           return_units=row['return_units'], is_holiday=row['is_holiday']))
    return output


class TargetDay(NamedTuple):
    calendar_date: date
    is_weekend: bool
    is_holiday: bool


def load_target_day(conn: pyodbc.Connection, target: date) -> TargetDay:
    row = conn.execute("""
        SELECT calendar_date, is_weekend, is_holiday
        FROM week16.prediction_calendar WHERE calendar_date=?
    """, target).fetchone()
    if row is None:
        raise LabError(f'missing prediction calendar for {target}')
    return TargetDay(*row)


def forecast(rows: list[Row], day: TargetDay) -> Record:
    last = rows[-1]
    avg = recent_mean(rows[-7:])
    x = [int(day.is_weekend), int(day.is_holiday), int(last['net_units']), avg]
    raw = float(fit(rows[7:]).predict([x])[0])
    stock = int(last['closing_stock'])
    prediction, units, safety, suggested = advice(raw, avg, stock)
    return dict(goods_id=int(last['goods_id']), raw_prediction=raw, prediction=prediction,
                forecast_units=units, avg_7=avg, stock_date=last['sales_date'],
                current_stock=stock, safety_stock=safety, suggested_units=suggested)


def save_csv(path: Path, rows: list[Record] | list[Row]) -> None:
    with path.open('w', encoding='utf-8', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator='\n')
        writer.writeheader()
        writer.writerows(rows)


def metrics(gid: str, rows: list[Record]) -> Record:
    return dict(goods_id=gid, n=len(rows),
                mae=mean(float(r['error']) for r in rows),
                baseline_mae=mean(float(r['baseline_error']) for r in rows))


def persist(conn: pyodbc.Connection, run_id: int, results: list[Record], fail: bool) -> None:
    conn.autocommit = False
    cursor = conn.cursor()
    for result in results:
        cursor.execute("""
            INSERT week16.prediction_result
            (run_id, goods_id, raw_prediction, prediction, forecast_units, avg_7,
             stock_date, current_stock, safety_stock, suggested_units)
            VALUES (?,?,?,?,?,?,?,?,?,?)
        """, run_id, result['goods_id'], result['raw_prediction'], result['prediction'],
            result['forecast_units'], result['avg_7'], result['stock_date'],
            result['current_stock'], result['safety_stock'], result['suggested_units'])
        if fail:
            raise LabError('simulated interruption after first insert')
    ids = cursor.execute('SELECT goods_id FROM week16.prediction_result WHERE run_id=?',
                         run_id).fetchall()
    if {r[0] for r in ids} != {p.id for p in PRODUCTS}:
        raise LabError('incomplete goods set')
    cursor.execute("""
        UPDATE week16.prediction_run SET status='SUCCESS', finished_at=SYSUTCDATETIME()
        WHERE run_id=? AND status='RUNNING'
    """, run_id)
    if cursor.rowcount != 1:
        raise LabError('unexpected run state')
    conn.commit()
    conn.autocommit = True


def run(conn: pyodbc.Connection, driver: str, fail: bool) -> int:
    cursor = conn.cursor()
    run_id, started = cursor.execute("""
        INSERT week16.prediction_run
        (dataset_id, prediction_date, train_start, train_end, test_start, test_end,
         refit_start, refit_end, model_name, features, safety_rule)
        OUTPUT inserted.run_id, inserted.started_at
        VALUES (?,?,?,?,?,?,?,?,?,?,?)
    """, DATASET_ID, TARGET, START_DATE+7*DAY, TRAIN_END_DATE, TRAIN_END_DATE+DAY,
        END_DATE, START_DATE+7*DAY, END_DATE, 'LinearRegression sklearn '+sklearn.__version__,
        ','.join(FEATURES), 'ceil(max(0,avg_7))').fetchone()
    cursor.close()
    folder = OUT / str(run_id)
    if folder.exists():
        folder = OUT / f'{run_id}-{started:%Y%m%dT%H%M%S%f}'
    print(f'run_id={run_id} folder={folder.name}')
    stage = 'read'
    try:
        folder.mkdir(parents=True)
        data = load_database('localhost', DB, driver)
        groups = histories(data['rows'])
        checks, _ = evaluate(data)
        for check in checks:
            if not check['passed']:
                raise LabError(check['name'])
        write_csv(folder/'input.csv', data['rows'])
        digest = sha256_file(folder/'input.csv')
        manifest = json.loads((OUT.parent/'week-15/manifest.json').read_text(encoding='utf8'))
        if digest != manifest['files']['full_dataset.csv']['sha256']:
            raise LabError('dataset differs from week15-sales-v1 archive')
        conn.execute('UPDATE week16.prediction_run SET input_sha256=? WHERE run_id=?',
                     digest, run_id)
        stage = 'calendar'
        day = load_target_day(conn, TARGET)
        summary = dict(manifest=data['manifest'], sha256=digest, checks=len(checks),
                       calendar_source='week16.prediction_calendar', target_calendar=day._asdict())
        (folder/'input.json').write_text(json.dumps(summary, default=str, indent=2,
                                                   ensure_ascii=False), encoding='utf8')
        stage = 'backtest'
        tests: list[Record] = []
        scores = []
        for gid, rows in groups.items():
            sample = backtest(rows)
            tests.extend(sample)
            scores.append(metrics(str(gid), sample))
        scores.append(metrics('ALL', tests))
        save_csv(folder/'test.csv', tests)
        save_csv(folder/'mae.csv', scores)
        stage = 'refit'
        results = [forecast(rows, day) for rows in groups.values()]
        stage = 'write'
        persist(conn, run_id, results, fail)
    except Exception as exc:
        # 避免把驱动返回的连接信息写进失败记录。
        reason = f'{stage}: {exc if isinstance(exc, LabError) else type(exc).__name__}'
        print(reason, file=sys.stderr)
        if not conn.autocommit:
            conn.rollback()
            conn.autocommit = True
        conn.execute("""
            UPDATE week16.prediction_run SET status='FAILED', failure_reason=?,
                   finished_at=SYSUTCDATETIME() WHERE run_id=? AND status='RUNNING'
        """, reason, run_id)
    runs = fetch_dicts(conn.cursor(), 'SELECT * FROM week16.prediction_run WHERE run_id=?', run_id)
    saved = fetch_dicts(conn.cursor(), """
        SELECT * FROM week16.prediction_result WHERE run_id=? ORDER BY goods_id
    """, run_id)
    save_csv(folder/'prediction_run.csv', runs)
    if saved:
        save_csv(folder/'prediction_result.csv', saved)
    print(runs[0]['status'], len(saved))
    return 0 if runs[0]['status'] == 'SUCCESS' and len(saved) == len(PRODUCTS) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--simulate-failure', action='store_true', help='在首行插入后触发回滚')
    args = parser.parse_args()
    try:
        driver = choose_driver(None)
        with closing(connect('localhost', DB, driver)) as conn:
            return run(conn, driver, args.simulate_failure)
    except (pyodbc.Error, RuntimeError, OSError) as exc:
        message = f'{type(exc).__name__}: check SQL Server, schema, run status and export path'
        print(message, file=sys.stderr)
        OUT.mkdir(parents=True, exist_ok=True)
        with (OUT/'errors.local.log').open('a', encoding='utf8') as log:
            print(message, file=log)
        return 2


if __name__ == '__main__':
    sys.exit(main())
