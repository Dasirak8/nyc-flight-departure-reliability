# NYC Flight Departure Reliability

**If fares and itineraries are otherwise comparable, start by checking flights scheduled from 06:00 to 09:59 local time.** In 2025, departures were substantially less likely to be 15+ minutes late in that window than from 16:00 to 19:59 at Newark (EWR), JFK, and LaGuardia (LGA). That earlier window also had a lower annual cancellation rate than the afternoon window at all three airports. This is a historical comparison, not a forecast for an individual flight.

![Weekday-by-hour heatmaps of departures delayed 15 minutes or more at EWR, JFK and LGA. Early morning cells are generally lighter than afternoon and evening cells.](outputs/delays.svg)

[Cancellation heatmaps](outputs/cancellations.svg) · [Exact weekday/hour counts](outputs/weekday_hour.csv) · [Monthly comparison](outputs/monthly_window.csv)

## What the data showed

| Origin | Scheduled in 2025 | 15+ min late: 06:00–09:59 → 16:00–19:59 | Cancelled: 06:00–09:59 → 16:00–19:59 |
|:--|--:|--:|--:|
| EWR | 120,286 | 11.2% → 31.1% | 1.37% → 3.58% |
| JFK | 104,760 | 10.8% → 27.9% | 1.34% → 2.50% |
| LGA | 135,725 | 9.2% → 33.6% | 2.04% → 4.68% |

- **The delay pattern wasn't driven by a single month.** The 06:00–09:59 delay rate was lower than the 16:00–19:59 rate in all 12 months at each airport. The cancellation comparison was less consistent: 12 months at EWR and 10 each at JFK and LGA.
- **The two metrics can point to different booking windows.** LGA had fewer departure delays in the morning than at 10:00–15:59 (9.2% vs. 21.6%), but the midday cancellation rate was lower (1.76% vs. 2.04%).
- **Don't overread overnight cells.** The entire 00:00–05:59 window accounted for under 1.1% of the scheduled flights across the three airports. The charts mute cells under 200 observations in the relevant denominator; the CSV keeps those counts for inspection. A blank rate means no denominator, not 0%.

## Data and definitions

`data/source-lock.json` pins the official U.S. Bureau of Transportation Statistics Reporting Carrier On-Time Performance archives for January–December 2025. Results cover **360,771 scheduled domestic nonstop legs** originating at EWR, JFK, or LGA. This is the reporting-carrier dataset, not a census of all flights (and not international departures or passenger counts).[1][3]

- **Time slot:** origin-local *scheduled* departure date and hour (`FlightDate`, `CRSDepTime`). Bucketing by scheduled time keeps cancelled flights in the correct slot and avoids shifting delayed flights to a later hour.[2]
- **15+ minute departure delay rate:** `DepDel15 = 1` divided by non-cancelled flights with a nonblank delay flag. Cancelled rows never enter this denominator. A diverted flight can still count if its departure delay is reported.[2]
- **Cancellation rate:** `Cancelled = 1` divided by all scheduled legs in scope.[2]
- **Calendar and key checks:** 365 dates at each airport, with reported weekdays and scheduled time blocks checked; no collisions on the candidate leg key (date, operating reporting carrier DOT ID, flight number, origin, destination and scheduled time). The pipeline rejects collisions rather than silently dropping rows.

### Audit

7,001,619 source rows scanned; 360,771 in scope. Counts reconcile to **9,267 cancelled + 351,504 non-cancelled with a reported delay flag + 0 non-cancelled with a missing delay flag**. Among the 351,504, **77,040** were at least 15 minutes late. A further 633 cancelled rows carried a departure-delay flag; none enter the delay metric. See [audit.json](outputs/audit.json) and [airport.csv](outputs/airport.csv).

### Limits

These are flight-weighted historical comparisons, not causal estimates. Time slots can differ in their routes, carriers, seasons, weather, and upstream aircraft rotations. Restrict comparisons to your route and carrier where possible. The analysis doesn't measure arrival reliability, missed connections or how many people were affected. A useful next step is checking whether the pattern holds within comparable carrier–route pairs and a separate year.

## Reproduce

Python 3.11+ with its bundled `sqlite3`; no third-party packages. Verified on Python 3.14.9 / SQLite 3.53.1. The first rebuild downloads about 355 MB of ZIPs; later runs reuse verified files. Raw data and the row-level SQLite file stay local. The checked-in tables and SVGs are aggregate outputs.

```sh
python -m unittest discover -s tests -v
python rebuild.py
```

For a clean replay, use paths that do not already exist:

```sh
python rebuild.py --cache replay/cache --work replay/work --out replay/outputs
```

| Path | Purpose |
|:--|:--|
| `data/source-lock.json` | Exact download URL, ZIP size, SHA-256 and CSV member for each month |
| `flightstudy.py` | Verify bytes, stream each ZIP member, check calendar and outcome fields, build SQLite |
| `sql/metrics.sql` | Calculate count denominators by airport, weekday/hour, broad time window and month |
| `metrics.py` | Reconcile counts, calculate rates and render standalone SVG heatmaps |
| `rebuild.py` | Run the pipeline and export four CSVs, an audit JSON and two SVGs |
| `tests/` | Regression checks for calendar, schema, duplicates, checksums, denominators and deterministic output |

The checksum lock is intentionally strict. If BTS revises a ZIP in place, the build stops rather than silently mixing versions. Keep a known-good cache for offline row-level rebuilds.

Personal portfolio case study, built with AI assistance. Not affiliated with BTS or any airline.

## Sources

[1] https://www.bts.gov/explore-topics-and-geography/modes/aviation/number-39-technical-directive-reporting-time — BTS 2025 Technical Reporting Directive No. 39

[2] https://www.transtats.bts.gov/Fields.asp?gnoyr_VQ=FGJ

[3] https://www.transtats.bts.gov/PREZIP
