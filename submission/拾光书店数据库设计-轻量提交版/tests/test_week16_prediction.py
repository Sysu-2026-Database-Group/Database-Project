import csv
import sys
import unittest
from unittest.mock import Mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))

from train_predict import TARGET, LabError, TargetDay, advice, backtest, forecast, histories, load_target_day


class PredictionTests(unittest.TestCase):
    def setUp(self) -> None:
        with (ROOT/'db/results/week-15/full_dataset.csv').open(encoding='utf8') as f:
            self.rows = list(csv.DictReader(f))

    def test_rounding_and_stock(self) -> None:
        self.assertEqual(advice(5.2, 3.4, 7), (5.2, 6, 4, 3))
        self.assertEqual(advice(5.2, 3.4, 10)[-1], 0)
        self.assertEqual(advice(5.2, 3.4, 11)[-1], 0)
        self.assertEqual(advice(-0.6, 3.4, 1), (0, 0, 4, 3))
        self.assertEqual(advice(-2, -1, 0), (0, 0, 0, 0))

    def test_missing_date(self) -> None:
        with self.assertRaisesRegex(LabError, '2026-09-17'):
            histories(self.rows[1:])

    def test_missing_feature(self) -> None:
        self.rows[7]['rolling_7_net_units'] = ''
        with self.assertRaisesRegex(LabError, 'missing feature'):
            histories(self.rows)

    def test_bad_window(self) -> None:
        self.rows[60]['rolling_7_net_units'] = '999'
        with self.assertRaisesRegex(LabError, 'window mismatch'):
            histories(self.rows)

    def test_no_future_labels(self) -> None:
        group = histories(self.rows)[101]
        before = backtest(group)
        for row in group[60:]:
            row['net_units'] = '500'
        for row in group[61:]:
            row['lag_1_net_units'] = '500'
        after = backtest(group)
        self.assertEqual(before[0]['raw'], after[0]['raw'])
        self.assertNotEqual(before[0]['actual'], after[0]['actual'])

    def test_missing_calendar_fails(self) -> None:
        conn = Mock()
        conn.execute.return_value.fetchone.return_value = None
        with self.assertRaisesRegex(LabError, 'missing prediction calendar for 2026-12-16'):
            load_target_day(conn, TARGET)

    def test_database_calendar_drives_prediction(self) -> None:
        conn = Mock()
        group = histories(self.rows)[101]
        normal = forecast(group, TargetDay(TARGET, False, False))
        for flags in [(True, False), (False, True)]:
            conn.execute.return_value.fetchone.return_value = (TARGET, *flags)
            day = load_target_day(conn, TARGET)
            self.assertEqual(day, TargetDay(TARGET, *flags))
            self.assertNotEqual(forecast(group, day)['raw_prediction'], normal['raw_prediction'])

    def test_sample_counts_and_target_features(self) -> None:
        groups = histories(self.rows)
        self.assertEqual(len(groups), 6)
        for group in groups.values():
            tests = backtest(group)
            self.assertEqual(len(tests), 30)
            self.assertEqual(tests[0]['sales_date'], '2026-11-16')
            self.assertEqual(tests[-1]['sales_date'], '2026-12-15')
            result = forecast(group, TargetDay(TARGET, False, False))
            self.assertEqual(result['stock_date'], '2026-12-15')
            self.assertEqual(result['avg_7'], round(sum(int(r['net_units']) for r in group[-7:])/7, 4))
            self.assertGreaterEqual(result['prediction'], 0)
