import csv
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from io import StringIO
from threading import Thread
from pathlib import Path
import tempfile
import unittest
from zipfile import ZipFile

from flightstudy import acquire, connect, load_archive, scheduled_hour, validate_lock

FIELDS = ['FlightDate', 'DayOfWeek', 'Origin', 'DestAirportID', 'DOT_ID_Reporting_Airline',
          'Flight_Number_Reporting_Airline', 'CRSDepTime', 'DepTimeBlk', 'Cancelled', 'DepDel15']


def fixture(path, rows, member='flights.csv', header=FIELDS):
    stream = StringIO(newline='')
    writer = csv.writer(stream)
    writer.writerow(header + [''])
    writer.writerows([*row, ''] for row in rows)
    with ZipFile(path, 'w') as archive:
        archive.writestr(member, stream.getvalue())
    data = path.read_bytes()
    return {'file': path.name, 'url': path.as_uri(), 'size': len(data),
            'sha256': hashlib.sha256(data).hexdigest(), 'month': '2025-01', 'member': member}


def flight(airport='JFK', number='20', cancel='0.00', late='1.00',
           date='2025-01-01', weekday='3', clock='0659', block='0600-0659'):
    return [date, weekday, airport, '12892', '19805', number, clock, block, cancel, late]


class IngestTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / 'sample.zip'
        self.db = connect()
        self.addCleanup(self.db.close)

    def test_selected_rows_exclude_other_origins_and_classify_outcomes(self):
        archive = fixture(self.path, [flight(), flight(airport='DFW'),
                          flight(number='21', cancel='1.00', late=''),
                          flight(number='22', late=''),
                          flight(number='23', cancel='1.00', late='1.00')])
        audit = load_archive(self.db, self.path, archive, check_calendar=False)
        self.assertEqual(audit['scanned'], 5)
        self.assertEqual(audit['scoped'], 4)
        self.assertEqual(audit['canceled_with_delay_flag'], 1)
        self.assertEqual(self.db.execute('SELECT weekday, hour, cancelled, dep_del15 FROM flights ORDER BY flight_no').fetchall(),
                         [(3, 6, 0, 1), (3, 6, 1, None), (3, 6, 0, None), (3, 6, 1, None)])

    def test_validates_midnight_and_rejects_bad_times(self):
        self.assertEqual(scheduled_hour('2400', '0001-0559'), 0)
        self.assertEqual(scheduled_hour('0500', '0001-0559'), 5)
        for clock, block in [('2460', '0001-0559'), ('1260', '1200-1259'), ('0600', '0700-0759')]:
            with self.subTest(clock=clock):
                with self.assertRaisesRegex(ValueError, 'time'):
                    scheduled_hour(clock, block)

    def test_wrong_partition_or_weekday_fails(self):
        for row in [flight(date='2024-12-31', weekday='2'), flight(weekday='2')]:
            with self.subTest(row=row):
                with self.assertRaisesRegex(ValueError, 'calendar'):
                    load_archive(self.db, self.path, fixture(self.path, [row]), check_calendar=False)

    def test_duplicate_candidate_key_fails_without_counting_it(self):
        archive = fixture(self.path, [flight(), flight(late='0.00')])
        with self.assertRaisesRegex(ValueError, 'duplicate flight'):
            load_archive(self.db, self.path, archive, check_calendar=False)
        self.assertEqual(self.db.execute('SELECT COUNT(*) FROM flights').fetchone()[0], 0)

    def test_missing_airport_days_fail(self):
        with self.assertRaisesRegex(ValueError, 'incomplete day coverage'):
            load_archive(self.db, self.path, fixture(self.path, [flight()]))

    def test_missing_schema_field_fails(self):
        with self.assertRaisesRegex(ValueError, 'schema'):
            load_archive(self.db, self.path, fixture(self.path, [], header=FIELDS[:-1]))

    def test_clean_acquire_and_cache_tamper_without_overwrite(self):
        entry = fixture(self.path, [flight()])
        clean = acquire(entry, self.root / 'cache')
        self.assertEqual(self.path.read_bytes(), clean.read_bytes())
        changed = bytearray(clean.read_bytes())
        changed[10] ^= 1
        clean.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            acquire(entry, self.root / 'cache')
        self.assertEqual(clean.read_bytes(), changed)

    def test_acquire_accepts_the_publishers_zip_content_type(self):
        entry = fixture(self.path, [flight()])
        blob = self.path.read_bytes()

        class Server(BaseHTTPRequestHandler):
            def do_GET(self):
                accepted = self.headers.get('Accept', '').split(', ')
                if not ({'*/*', 'application/x-zip-compressed'} & set(accepted)):
                    self.send_error(406)
                    return
                self.send_response(200)
                self.send_header('Content-Type', 'application/x-zip-compressed')
                self.send_header('Content-Length', str(len(blob)))
                self.end_headers()
                self.wfile.write(blob)

            def log_message(self, *_):
                pass

        with HTTPServer(('127.0.0.1', 0), Server) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                entry['url'] = f'http://127.0.0.1:{server.server_port}/sample.zip'
                self.assertEqual(acquire(entry, self.root / 'cache').read_bytes(), blob)
            finally:
                server.shutdown()
                thread.join()

    def test_failed_acquire_does_not_install_file(self):
        entry = fixture(self.path, [flight()])
        entry['sha256'] = '0' * 64
        cache = self.root / 'new-cache'
        with self.assertRaisesRegex(ValueError, 'SHA-256'):
            acquire(entry, cache)
        self.assertEqual(list(cache.iterdir()), [])

    def test_lock_checks_full_fixed_calendar(self):
        with self.assertRaisesRegex(ValueError, '12 calendar months'):
            validate_lock({'year': 2025, 'archives': [fixture(self.path, [flight()])]})
