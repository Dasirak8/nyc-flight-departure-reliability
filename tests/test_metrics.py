from html.parser import HTMLParser
import unittest
from xml.etree import ElementTree

from flightstudy import connect
from metrics import collect, heatmap


class MetricTest(unittest.TestCase):
    def setUp(self):
        self.db = connect()
        self.addCleanup(self.db.close)
        rows = [(6, 0, 1), (6, 0, 0), (6, 1, None), (6, 0, None), (17, 0, 1)]
        self.db.executemany('INSERT INTO flights VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)',
                            [('2025-01-01', 3, 'JFK', 12892, 19805, i, f'{hour:02}00',
                              hour, cancel, late) for i, (hour, cancel, late) in enumerate(rows)])

    def test_rates_use_distinct_denominators_and_missing_is_not_ontime(self):
        tabs = collect(self.db)
        row = next(r for r in tabs['weekday_hour'] if (r['origin'], r['weekday'], r['hour']) == ('JFK', 3, 6))
        self.assertEqual([row[k] for k in ('scheduled', 'cancelled', 'delay_known', 'delay_missing', 'late_15')], [4, 1, 2, 1, 1])
        self.assertEqual(row['cancel_rate_pct'], 25.0)
        self.assertEqual(row['late_rate_pct'], 50.0)
        self.assertEqual(next(r['scheduled'] for r in tabs['airport'] if r['origin'] == 'JFK'), 5)

    def test_complete_grid_marks_empty_cells_without_rates(self):
        rows = collect(self.db)['weekday_hour']
        self.assertEqual(len(rows), 3 * 7 * 24)
        self.assertEqual(len({(r['origin'], r['weekday'], r['hour']) for r in rows}), len(rows))
        empty = next(r for r in rows if r['origin'] == 'LGA')
        self.assertEqual(empty['scheduled'], 0)
        self.assertIsNone(empty['cancel_rate_pct'])
        self.assertIsNone(empty['late_rate_pct'])

    def test_monthly_windows_roll_up_using_counts(self):
        rows = collect(self.db)['monthly_window']
        self.assertEqual([(r['month'], r['window'], r['scheduled']) for r in rows],
                         [('2025-01', '06:00-09:59', 4), ('2025-01', '16:00-19:59', 1)])

    def test_svg_has_two_separate_metric_denominators_and_neutral_sparse_cells(self):
        rows = collect(self.db)['weekday_hour']
        for metric, denominator, n in [('late', 'non-cancelled flights with a reported delay flag', 2),
                                       ('cancel', 'scheduled flights', 4)]:
            svg = heatmap(rows, metric, minimum=3)
            tree = ElementTree.fromstring(svg)
            titles = [item.text for item in tree.findall('.//{http://www.w3.org/2000/svg}rect/{http://www.w3.org/2000/svg}title')]
            self.assertEqual(len(titles), 504)
            self.assertTrue(any('JFK Wed 06:00' in t and f'{n} {denominator}' in t for t in titles))
            self.assertIn(f'Percent of {denominator}', svg)
            self.assertIn('Below volume threshold', svg)
            self.assertIn('No scheduled flights', svg)
