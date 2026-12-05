"""Command-line entry point for the complete case-study rebuild."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import csv
import json
from pathlib import Path
import tempfile

from flightstudy import ROOT, acquire, connect, load_archive, validate_lock
from metrics import collect, heatmap


def rebuild(archives, cache, out, work, *, check_calendar=True):
    out.mkdir(parents=True, exist_ok=True)
    work.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=4) as workers:
        paths = list(workers.map(lambda a: acquire(a, cache), archives))
    with tempfile.TemporaryDirectory(dir=work) as scratch, tempfile.TemporaryDirectory(dir=out) as exports:
        dbpath = Path(scratch) / 'flights.sqlite'
        staging = Path(exports)
        with closing(connect(dbpath)) as db:
            loads = []
            for path, archive in zip(paths, archives, strict=True):
                loaded = load_archive(db, path, archive, check_calendar=check_calendar)
                loads.append(loaded)
                print(f"{loaded['month']}: {loaded['scoped']:,} scheduled departures", flush=True)
            tables = collect(db)
        for name, rows in tables.items():
            if not rows:
                raise ValueError(f'no results for {name}')
            with (staging / f'{name}.csv').open('w', encoding='utf-8', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=list(rows[0]), lineterminator='\n')
                writer.writeheader()
                writer.writerows(rows)
        panels = {'delays.svg': heatmap(tables['weekday_hour'], 'late'),
                  'cancellations.svg': heatmap(tables['weekday_hour'], 'cancel')}
        for name, svg in panels.items():
            (staging / name).write_text(svg, encoding='utf-8', newline='\n')
        audit = {
            'source_rows': sum(row['scanned'] for row in loads),
            'scheduled': sum(row['scheduled'] for row in tables['airport']),
            'delay_known': sum(row['delay_known'] for row in tables['airport']),
            'delay_missing': sum(row['delay_missing'] for row in tables['airport']),
            'late_15': sum(row['late_15'] for row in tables['airport']),
            'cancelled': sum(row['cancelled'] for row in tables['airport']),
            'airport_days': {origin: sum(row['airport_days'][origin] for row in loads)
                             for origin in loads[0]['airport_days']},
            'heatmap_minimum_denominator': 200,
            'canceled_with_delay_flag': sum(row['canceled_with_delay_flag'] for row in loads),
            'monthly_loads': loads,
        }
        if audit['scheduled'] != sum(row['scoped'] for row in loads):
            raise ValueError('load audit mismatches the schedule totals')
        (staging / 'audit.json').write_text(json.dumps(audit, indent=2) + '\n', encoding='utf-8', newline='\n')
        dbpath.replace(work / 'flights.sqlite')
        for file in sorted(staging.iterdir()):
            file.replace(out / file.name)
    print(f"Verified {audit['scheduled']:,} scheduled departures from {audit['source_rows']:,} rows.")
    return audit


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, default=ROOT / 'cache', help='verified download cache directory')
    parser.add_argument('--out', type=Path, default=ROOT / 'outputs', help='aggregate export directory')
    parser.add_argument('--work', type=Path, default=ROOT / 'work', help='local SQLite workspace')
    args = parser.parse_args()
    lock = json.loads((ROOT / 'data' / 'source-lock.json').read_text(encoding='utf-8'))
    rebuild(validate_lock(lock), args.cache, args.out, args.work)


if __name__ == '__main__':
    main()
