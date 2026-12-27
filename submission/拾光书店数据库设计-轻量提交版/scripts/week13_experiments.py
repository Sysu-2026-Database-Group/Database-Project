"""Replay the Week 13 SSMS steps using two SQL connections and an observer."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
import re
from time import monotonic, sleep

import pyodbc


SQL = Path(__file__).resolve().parents[1] / 'db' / 'week-13'
STEPS = re.compile(r'^-- STEP ([A-Z0-9_]+)\s*$', re.MULTILINE)


def execute(connection: pyodbc.Connection, statement: str, *parameters: int) -> list[tuple]:
    with closing(connection.cursor()) as cursor:
        cursor.execute(statement, *parameters)
        rows = []
        while True:
            if cursor.description:
                rows.extend(map(tuple, cursor.fetchall()))
            if not cursor.nextset():
                return rows


def read(name: str) -> str:
    return (SQL / f'{name}.sql').read_text(encoding='utf-8')


def expect(observed: list[tuple], expected: list[tuple]) -> None:
    if observed != expected:
        raise RuntimeError(f'Week 13 expected {expected!r}, got {observed!r}')


def replay(connection_string: str) -> None:
    with closing(pyodbc.connect(connection_string, autocommit=True, timeout=5)) as monitor:
        monitor.timeout = 20
        execute(monitor, read('setup'))
        try:
            run_sessions(connection_string, monitor)
        finally:
            execute(monitor, read('cleanup'))


def run_sessions(connection_string: str, monitor: pyodbc.Connection) -> None:
    with (
        closing(pyodbc.connect(connection_string, autocommit=True, timeout=5)) as a,
        closing(pyodbc.connect(connection_string, autocommit=True, timeout=5)) as b,
        ThreadPoolExecutor(max_workers=1) as pool,
    ):
        a.timeout = b.timeout = 20
        info_a, = execute(a, read('session'))
        info_b, = execute(b, read('session'))
        a_id, b_id = info_a[0], info_b[0]
        rcsi = info_a[3]
        if a_id == b_id or info_a[3:] != info_b[3:]:
            raise RuntimeError('Expected distinct sessions with a shared baseline.')
        print(f'session A: {info_a}; session B: {info_b} (SPID, engine, edition, RCSI, isolation)')

        def step(experiment: str, label: str) -> list[tuple]:
            side = label[0].lower()
            _, *parts = STEPS.split(read(f'{experiment}-{side}'))
            statement = dict(zip(parts[::2], parts[1::2], strict=True))[label]
            print(f'{experiment} {label} start', flush=True)
            rows = execute(a if side == 'a' else b, statement)
            print(f'{experiment} {label} complete: {rows}', flush=True)
            return rows

        def wait_for_lock(waiter: int, owner: int) -> None:
            deadline = monotonic() + 5
            while monotonic() < deadline:
                requests = execute(monitor, '''
                    SELECT wait_type,wait_resource FROM sys.dm_exec_requests
                    WHERE session_id=? AND blocking_session_id=? AND wait_type LIKE 'LCK[_]M[_]%';
                ''', waiter, owner)
                if requests:
                    print(f'lock wait: {waiter} -> {owner}, {requests}')
                    print('DMV evidence (waiting requests, then locks):',
                          execute(monitor, 'DECLARE @a int=?,@b int=?;\n' + read('observe'), a_id, b_id))
                    return
                sleep(0.02)
            raise RuntimeError(f'No lock wait observed from {waiter} to {owner}.')

        def state(p: int, q: int, sale: int, receipt: int) -> None:
            rows = execute(monitor, '''
                SELECT product,quantity FROM dbo.week13_stock ORDER BY product;
                SELECT document,CONVERT(int,completed) FROM dbo.week13_document ORDER BY document;
            ''')
            print(f'committed state: {rows}')
            expect(rows, [('P', p), ('Q', q), ('R', receipt), ('S', sale)])

        def reset() -> None:
            for connection in (a, b):
                expect(execute(connection, 'SELECT @@TRANCOUNT;'), [(0,)])
            expect(execute(monitor, read('reset')), [('P', 10), ('Q', 8)])

        experiment = 'write-wait'
        for outcome, p, sale in [('COMMIT', 13, 1), ('ROLLBACK', 15, 0)]:
            reset()
            expect(step(experiment, 'A1'), [(8,)])
            receipt = pool.submit(step, experiment, 'B1')
            wait_for_lock(b_id, a_id)
            step(experiment, 'A2_' + outcome)
            receipt.result(timeout=10)
            state(p, 8, sale, 1)

        experiment = 'dirty-read'
        reset()
        step(experiment, 'A1')
        expect(step(experiment, 'B1_DIRTY'), [(15,)])
        step(experiment, 'A2')
        state(10, 8, 0, 0)
        reset()
        step(experiment, 'A1')
        if rcsi:
            expect(step(experiment, 'B1_COMMITTED'), [(10,)])
            step(experiment, 'A2')
            reset()
            step(experiment, 'A1')
        read_committed = pool.submit(step, experiment, 'B1_LOCKING' if rcsi else 'B1_COMMITTED')
        wait_for_lock(b_id, a_id)
        step(experiment, 'A2')
        expect(read_committed.result(timeout=10), [(10,)])
        state(10, 8, 0, 0)

        experiment = 'repeatable-read'
        reset()
        expect(step(experiment, 'A1_COMMITTED'), [(10,)])
        step(experiment, 'B1')
        expect(step(experiment, 'A2'), [(15,)])
        state(15, 8, 0, 1)
        reset()
        expect(step(experiment, 'A1_REPEATABLE'), [(10,)])
        receipt = pool.submit(step, experiment, 'B1')
        wait_for_lock(b_id, a_id)
        expect(step(experiment, 'A2'), [(10,)])
        receipt.result(timeout=10)
        state(15, 8, 0, 1)

        experiment = 'deadlock'
        reset()
        step(experiment, 'A1')
        step(experiment, 'B1_REVERSE')
        sale = pool.submit(step, experiment, 'A2')
        wait_for_lock(a_id, b_id)
        expect(step(experiment, 'B2_REVERSE'), [(1205, 0)])
        sale.result(timeout=10)
        state(8, 7, 1, 0)
        reset()
        step(experiment, 'A1')
        receipt = pool.submit(step, experiment, 'B1_ORDERED')
        wait_for_lock(b_id, a_id)
        step(experiment, 'A2')
        receipt.result(timeout=10)
        state(13, 12, 1, 1)

        for connection, spid in [(a, a_id), (b, b_id)]:
            expect(execute(connection, 'SELECT @@TRANCOUNT;'), [(0,)])
            expect(execute(connection, read('session-cleanup')), [(spid, 0)])
        print('Week 13 dual-session experiments PASS')
