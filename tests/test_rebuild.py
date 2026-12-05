import csv
from pathlib import Path
import sqlite3
import tempfile
import unittest

from rebuild import rebuild
from test_ingest import fixture, flight


class RebuildTest(unittest.TestCase):
    def test_small_full_rebuild_is_repeatable_and_preserves_old_outputs_on_failure(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            archive = root / 'source.zip'
            entry = fixture(archive, [flight()])
            out = root / 'outputs'
            work = root / 'work'
            cache = root / 'cache'
            rebuild([entry], cache, out, work, check_calendar=False)
            first = {p.name: p.read_bytes() for p in out.iterdir()}
            self.assertEqual(set(first), {'airport.csv', 'weekday_hour.csv', 'window.csv',
                                          'monthly_window.csv', 'audit.json', 'delays.svg', 'cancellations.svg'})
            rebuild([entry], cache, out, work, check_calendar=False)
            self.assertEqual(first, {p.name: p.read_bytes() for p in out.iterdir()})
            self.assertEqual(next(csv.DictReader(first['airport.csv'].decode().splitlines()))['late_rate_pct'], '100.0')
            db = sqlite3.connect(work / 'flights.sqlite')
            try:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM flights').fetchone()[0], 1)
            finally:
                db.close()
            with self.assertRaisesRegex(ValueError, 'size|SHA-256'):
                rebuild([{**entry, 'size': 1}], cache, out, work, check_calendar=False)
            self.assertEqual(first, {p.name: p.read_bytes() for p in out.iterdir()})
