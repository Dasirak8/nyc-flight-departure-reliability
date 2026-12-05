"""Aggregate, reconcile and visualize departure reliability."""

from html import escape
import sqlite3

from flightstudy import AIRPORTS, ROOT

COUNTS = ('scheduled', 'cancelled', 'delay_known', 'delay_missing', 'late_15')
DAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')
TABLES = {
    'airport': 'SELECT * FROM airport_totals ORDER BY origin',
    'weekday_hour': 'SELECT * FROM hourly_totals ORDER BY origin, weekday, hour',
    'window': 'SELECT * FROM window_totals ORDER BY origin, window',
    'monthly_window': 'SELECT * FROM monthly_window_totals ORDER BY origin, month, window',
}


def rate(numerator, denominator):
    return round(100 * numerator / denominator, 4) if denominator else None


def collect(db):
    db.executescript((ROOT / 'sql' / 'metrics.sql').read_text(encoding='utf-8'))
    db.row_factory = sqlite3.Row
    tables = {}
    for name, query in TABLES.items():
        rows = [dict(row) for row in db.execute(query)]
        for r in rows:
            if (r['cancelled'] + r['delay_known'] + r['delay_missing'] != r['scheduled']
                    or not 0 <= r['late_15'] <= r['delay_known']):
                raise ValueError(f'outcomes fail reconciliation in {name}: {r}')
            r['cancel_rate_pct'] = rate(r['cancelled'], r['scheduled'])
            r['late_rate_pct'] = rate(r['late_15'], r['delay_known'])
        tables[name] = rows
    total = sum(row['scheduled'] for row in tables['airport'])
    if total != db.execute('SELECT COUNT(*) FROM flights').fetchone()[0]:
        raise ValueError('grouped schedules do not match the input')
    for airport in AIRPORTS:
        expected = [sum(r[k] for r in tables['airport'] if r['origin'] == airport) for k in COUNTS]
        for name, rows in tables.items():
            if [sum(r[k] for r in rows if r['origin'] == airport) for k in COUNTS] != expected:
                raise ValueError(f'{airport} counts fail reconciliation in {name}')
    return tables


def heatmap(rows, metric, minimum=200):
    if metric == 'late':
        title, denom, desc, cap = ('Departures delayed 15+ minutes', 'delay_known',
                                   'non-cancelled flights with a reported delay flag', 40)
    elif metric == 'cancel':
        title, denom, desc, cap = 'Flight cancellations', 'scheduled', 'scheduled flights', 12
    else:
        raise ValueError('unknown metric')
    palette = ('#e6f2ed', '#bedfd1', '#8ac7b8', '#52a59e', '#287e82', '#1a5362', '#163447')
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="1110" height="822" viewBox="0 0 1110 822" role="img" aria-labelledby="title subtitle">',
           f'<title id="title">{escape(title)} by scheduled departure time</title>',
           '<desc id="subtitle">Three weekday-by-hour heatmaps: EWR, JFK and LGA. The companion CSV contains exact counts and rates.</desc>',
           '<rect width="1110" height="822" fill="#fbfcfd"/>',
           '<g font-family="system-ui, sans-serif" fill="#182e40">']

    def txt(x, y, text, size=13, extra=''):
        out.append(f'<text x="{x}" y="{y}" font-size="{size}" {extra}>{escape(text)}</text>')

    txt(28, 31, 'NEW YORK CITY  /  REPORTING-CARRIER DOMESTIC FLIGHTS  /  2025', 13, 'font-weight="700" letter-spacing="1.2"')
    txt(28, 64, title, 28, 'font-weight="750"')
    txt(28, 89, f'Local scheduled hour × weekday. Percent of {desc}; colored cells have at least {minimum} in the denominator.', 14)
    keyed = {(r['origin'], r['weekday'], r['hour']): r for r in rows}
    for j, airport in enumerate(AIRPORTS):
        top = 119 + j * 209
        txt(28, top + 7, airport, 19, 'font-weight="700"')
        for hour in range(24):
            txt(113 + 40 * hour, top + 26, f'{hour:02}', 11, 'text-anchor="middle"')
        for d, day in enumerate(DAYS, start=1):
            y = top + 32 + (d - 1) * 21
            txt(33, y + 14, day, 12)
            for h in range(24):
                r = keyed[(airport, d, h)]
                p = r['late_rate_pct' if metric == 'late' else 'cancel_rate_pct']
                n = r[denom]
                if not r['scheduled']:
                    color, stroke = '#fbfcfd', '#dce5eb'
                elif n < minimum:
                    color, stroke = '#dce5eb', 'none'
                else:
                    color = palette[min(6, int(p * 6 / cap))]
                    stroke = 'none'
                detail = f'{p:.1f}%' if p is not None else 'no rate'
                tip = f'{airport} {day} {h:02}:00 • {detail} • {n:,} {desc} • {r["scheduled"]:,} scheduled'
                out.append(f'<rect x="{94 + 40 * h}" y="{y}" width="38" height="19" rx="2" fill="{color}" stroke="{stroke}"><title>{escape(tip)}</title></rect>')
    for i, color in enumerate(palette):
        x = 28 + i * 71
        out.append(f'<rect x="{x}" y="743" width="69" height="13" rx="2" fill="{color}"/>')
        txt(x, 775, f'{i * cap / 6:.1f}%'+ ('+' if i == 6 else ''), 11)
    for x, color, stroke, label in [(586, '#dce5eb', 'none', 'Below volume threshold'),
                                     (811, '#fbfcfd', '#dce5eb', 'No scheduled flights')]:
        out.append(f'<rect x="{x}" y="743" width="15" height="13" rx="2" fill="{color}" stroke="{stroke}"/>')
        txt(x + 22, 754, label, 12)
    txt(28, 804, 'Source: U.S. Bureau of Transportation Statistics  ·  Exact counts and rates: outputs/weekday_hour.csv', 12)
    return '\n'.join(out + ['</g>', '</svg>', ''])
