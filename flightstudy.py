"""Rebuild the NYC departure study from pinned, official BTS ZIP files."""

import calendar
import csv
from datetime import date
import hashlib
import io
import json
from pathlib import Path
import re
import sqlite3
import tempfile
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent
BASE = 'https://www.transtats.bts.gov/PREZIP/'
AIRPORTS = ('EWR', 'JFK', 'LGA')
YEAR = 2025
MIB = 1024 * 1024
FIELDS = ('FlightDate', 'DayOfWeek', 'Origin', 'DestAirportID', 'DOT_ID_Reporting_Airline',
          'Flight_Number_Reporting_Airline', 'CRSDepTime', 'DepTimeBlk', 'Cancelled', 'DepDel15')
SCHEMA = '''
CREATE TABLE flights (
    flight_date TEXT NOT NULL,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    origin TEXT NOT NULL CHECK (origin IN ('EWR', 'JFK', 'LGA')),
    dest_id INTEGER NOT NULL,
    carrier_id INTEGER NOT NULL,
    flight_no INTEGER NOT NULL,
    sched_time TEXT NOT NULL,
    hour INTEGER NOT NULL CHECK (hour BETWEEN 0 AND 23),
    cancelled INTEGER NOT NULL CHECK (cancelled IN (0, 1)),
    dep_del15 INTEGER CHECK (dep_del15 IS NULL OR (dep_del15 IN (0, 1) AND cancelled = 0)),
    PRIMARY KEY (flight_date, origin, dest_id, carrier_id, flight_no, sched_time)
) WITHOUT ROWID;
'''


def validate_lock(lock):
    archives = lock['archives']
    if lock['year'] != YEAR or [a['month'] for a in archives] != [f'{YEAR}-{m:02}' for m in range(1, 13)]:
        raise ValueError('source lock must contain the 12 calendar months of 2025 in order')
    for i, a in enumerate(archives, start=1):
        stem = f'On_Time_Reporting_Carrier_On_Time_Performance_1987_present_{YEAR}_{i}'
        if (a['file'] != stem + '.zip' or a['url'] != BASE + a['file']
                or a['member'] != stem.replace('1987_present', '(1987_present)') + '.csv'
                or type(a['size']) is not int or not 0 < a['size'] <= 100 * MIB
                or not re.fullmatch(r'[a-f0-9]{64}', a['sha256'])):
            raise ValueError(f'invalid source lock entry: {a["month"]}')
    return archives


def verify_file(path, entry):
    if path.stat().st_size != entry['size']:
        raise ValueError(f'pinned size mismatch: {path.name}')
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != entry['sha256']:
            raise ValueError(f'pinned SHA-256 mismatch: {path.name}')


def acquire(entry, cache):
    cache.mkdir(parents=True, exist_ok=True)
    dest = cache / entry['file']
    if dest.exists():
        verify_file(dest, entry)
        return dest
    request = Request(entry['url'], headers={'User-Agent': 'nyc-flight-reliability/1.0',
                                               'Accept': 'application/x-zip-compressed, application/zip, */*'})
    for attempt in range(3):
        with tempfile.NamedTemporaryFile(dir=cache, prefix=dest.name + '.', suffix='.part', delete=False) as temp:
            part = Path(temp.name)
        try:
            received = 0
            with urlopen(request, timeout=35) as response, part.open('wb') as stream:
                for chunk in iter(lambda: response.read(MIB), b''):
                    received += len(chunk)
                    if received > entry['size']:
                        raise ValueError(f'download exceeds pinned size: {dest.name}')
                    stream.write(chunk)
            verify_file(part, entry)
            part.replace(dest)
            return dest
        except (URLError, TimeoutError, ConnectionError) as exc:
            retryable = not isinstance(exc, HTTPError) or exc.code in {408, 429, 500, 502, 503, 504}
            if attempt == 2 or not retryable:
                raise
            sleep(attempt + 1)
        finally:
            part.unlink(missing_ok=True)


def connect(path=':memory:'):
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def scheduled_hour(clock, block):
    if not re.fullmatch(r'[0-9]{4}', clock):
        raise ValueError(f'invalid scheduled time: {clock!r}')
    hour, minute = int(clock[:2]), int(clock[2:])
    if clock == '2400':
        hour = 0
    if hour > 23 or minute > 59:
        raise ValueError(f'invalid scheduled time: {clock!r}')
    allowed = {'0001-0559', '0000-0559'} if hour < 6 else {f'{hour:02}00-{hour:02}59'}
    if block not in allowed:
        raise ValueError(f'scheduled time block mismatch: {clock} vs {block}')
    return hour


def flag(value):
    if value in {'0.00', '1.00'}:
        return int(value[0])
    raise ValueError(f'non-binary BTS flag: {value!r}')


def load_archive(db, path, entry, *, check_calendar=True):
    month = entry['month']
    year, month_no = map(int, month.split('-'))
    expected_days = set(range(1, calendar.monthrange(year, month_no)[1] + 1))
    days = {airport: set() for airport in AIRPORTS}
    audit = dict(month=month, scanned=0, scoped=0, canceled_with_delay_flag=0, midnight_2400=0)
    pending = []

    def insert():
        try:
            db.executemany('INSERT INTO flights VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)', pending)
        except sqlite3.IntegrityError as exc:
            raise ValueError(f'{month}: duplicate flight candidate key or invalid flight') from exc
        pending.clear()

    with db, ZipFile(path) as archive:
        [member] = [p for p in archive.infolist() if p.filename == entry['member']]
        if member.file_size > 512 * MIB:
            raise ValueError(f'{month}: uncompressed CSV exceeds bound')
        with archive.open(member) as source, io.TextIOWrapper(source, encoding='utf-8-sig', newline='') as text:
            reader = csv.reader(text)
            header = next(reader, [])
            if any(header.count(name) != 1 for name in FIELDS):
                raise ValueError(f'{month}: unexpected BTS CSV schema')
            positions = tuple(header.index(field) for field in FIELDS)
            for row in reader:
                audit['scanned'] += 1
                if len(row) != len(header):
                    raise ValueError(f'{month}: malformed row {reader.line_num}')
                if row[positions[2]] not in AIRPORTS:
                    continue
                day, weekday, origin, dest, carrier, number, clock, block, cancel, late = (
                    row[idx] for idx in positions)
                service_date = date.fromisoformat(day)
                if (service_date.isoformat() != day or not day.startswith(month + '-')
                        or str(service_date.isoweekday()) != weekday):
                    raise ValueError(f'{month}: calendar mismatch at {reader.line_num}')
                days[origin].add(service_date.day)
                cancelled = flag(cancel)
                delay = flag(late) if late else None
                audit['scoped'] += 1
                audit['midnight_2400'] += clock == '2400'
                audit['canceled_with_delay_flag'] += cancelled == 1 and delay is not None
                pending.append((day, int(weekday), origin, int(dest), int(carrier), int(number),
                                clock, scheduled_hour(clock, block), cancelled, None if cancelled else delay))
                if len(pending) >= 8_000:
                    insert()
            insert()
        if check_calendar and any(observed != expected_days for observed in days.values()):
            raise ValueError(f'{month}: incomplete day coverage for one or more airports')
    return {**audit, 'airport_days': {airport: len(observed) for airport, observed in days.items()}}
