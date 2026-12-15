"""Download FRED observations and analyze ten years of U.S. macro history."""

import argparse
import csv
import io
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from itertools import combinations
from math import isfinite
from pathlib import Path
from statistics import StatisticsError, correlation, median
from time import sleep
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile


DAILY = {"SP500": "sp500", "DGS10": "treasury_10y_pct",
         "BAA10Y": "baa_spread_pct", "T10YIE": "breakeven_10y_pct"}
MONTHLY = {"INDPRO": "industrial_production", "CPIAUCSL": "cpi"}
CHANGE_COLUMNS = ("sp500_return_pct", "treasury_10y_change_bp",
                  "baa_spread_change_bp", "breakeven_10y_change_bp")
WINDOW = 60
REGIMES = [f"{growth} Growth / {inflation} Inflation"
           for growth in ("High", "Low") for inflation in ("High", "Low")]


def month_offset(day, offset):
    year, month = divmod(day.year * 12 + day.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def download(series_id, start, end):
    query = urlencode({"id": series_id, "cosd": start, "coed": end})
    request = Request(f"https://fred.stlouisfed.org/graph/fredgraph.csv?{query}",
                      headers={"User-Agent": "MacroRegimes/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=35) as response:
                content = response.read()
            break
        except (URLError, TimeoutError) as error:
            if attempt == 2:
                raise RuntimeError(f"Could not download FRED series {series_id}: {error}") from error
            sleep(2 ** attempt)

    if content.startswith(b"PK\x03\x04"):
        with ZipFile(io.BytesIO(content)) as archive:
            csv_files = [name for name in archive.namelist() if name.lower().endswith(".csv")]
            if len(csv_files) != 1:
                raise RuntimeError(f"Expected one CSV in FRED download for {series_id}")
            content = archive.read(csv_files[0])

    reader = csv.DictReader(io.StringIO(content.decode("utf-8-sig")))
    header = reader.fieldnames or []
    if not header or header[0].lower() not in {"date", "observation_date"} or series_id not in header:
        raise RuntimeError(f"Unexpected CSV headers for {series_id}: {str(header)[:150]}")
    observations = {}
    for row in reader:
        day = date.fromisoformat(row[header[0]])
        value = (row[series_id] or "").strip()
        if start <= day <= end and value not in {"", "."}:
            number = float(value)
            if isfinite(number):
                observations[day] = number
    if not observations:
        raise RuntimeError(f"No FRED observations for {series_id} between {start} and {end}")
    return observations


def analyze_daily(series, start, end):
    dates = sorted(set().union(*(series[key] for key in DAILY)))
    levels = []
    changes = []
    previous = None
    for day in dates:
        values = tuple(series[key].get(day) for key in DAILY)
        if start <= day <= end:
            levels.append((day, *values))
        if None in values:
            continue
        if previous is not None:
            equity_return = 100 * (values[0] / previous[0] - 1)
            rate_changes = tuple(100 * (new - old) for new, old in zip(values[1:], previous[1:]))
            changes.append((day, equity_return, *rate_changes))
        previous = values

    pairs = list(combinations(range(len(CHANGE_COLUMNS)), 2))
    pair_names = [f"{CHANGE_COLUMNS[left]}__{CHANGE_COLUMNS[right]}" for left, right in pairs]
    rolling = []
    for stop, row in enumerate(changes, start=1):
        day = row[0]
        if not start <= day <= end:
            continue
        values = [None] * len(pairs)
        if stop >= WINDOW:
            columns = list(zip(*(entry[1:] for entry in changes[stop - WINDOW:stop])))
            for index, (left, right) in enumerate(pairs):
                try:
                    values[index] = correlation(columns[left], columns[right])
                except StatisticsError:
                    pass  # Pearson correlation is undefined for a constant series.
        rolling.append((*row, *values))
    return levels, rolling, pair_names


def analyze_monthly(series, start, end):
    rows = []
    month = start
    while month <= end:
        levels = [series[key].get(month) for key in MONTHLY]
        previous = [series[key].get(month_offset(month, -12)) for key in MONTHLY]
        rates = [100 * (new / old - 1) if new is not None and old else None
                 for new, old in zip(levels, previous)]
        rows.append((month, *levels, *rates))
        month = month_offset(month, 1)

    complete = [(growth, inflation) for _, _, _, growth, inflation in rows
                if growth is not None and inflation is not None]
    if not complete:
        raise RuntimeError("No months have both year-over-year rates")
    growth_cutoff, inflation_cutoff = map(median, zip(*complete))
    classified = []
    periods = []
    for row in rows:
        month, _, _, growth, inflation = row
        if growth is None or inflation is None:
            classified.append((*row, None))
            continue
        growth_label = "High" if growth >= growth_cutoff else "Low"
        inflation_label = "High" if inflation >= inflation_cutoff else "Low"
        regime = f"{growth_label} Growth / {inflation_label} Inflation"
        classified.append((*row, regime))
        if periods and periods[-1][0] == regime and month_offset(periods[-1][2], 1) == month:
            periods[-1][2] = month
            periods[-1][3] += 1
        else:
            periods.append([regime, month, month, 1])
    return classified, periods, growth_cutoff, inflation_cutoff


def write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(header)
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--end", type=date.fromisoformat, default=date.today(),
                        help="Last daily observation date to request (YYYY-MM-DD)")
    parser.add_argument("--output", type=Path, default=Path("output"))
    args = parser.parse_args()
    end = args.end
    daily_start = date(end.year - 10, end.month, 1) + timedelta(days=end.day - 1)
    if daily_start.month != end.month:
        daily_start -= timedelta(days=1)  # February 29 in a non-leap target year.
    monthly_start = month_offset(end, -120)
    monthly_end = month_offset(end, -1)
    sources = {**DAILY, **MONTHLY}
    with ThreadPoolExecutor(max_workers=4) as executor:
        requests = {key: executor.submit(download, key,
                                         daily_start - timedelta(days=110) if key in DAILY
                                         else month_offset(monthly_start, -12), end)
                    for key in sources}
        series = {key: request.result() for key, request in requests.items()}

    levels, rolling, pair_names = analyze_daily(series, daily_start, end)
    if not rolling or not any(value is not None for row in rolling for value in row[5:]):
        raise RuntimeError("Insufficient overlapping daily observations for rolling correlations")
    monthly, periods, growth_cutoff, inflation_cutoff = analyze_monthly(series, monthly_start, monthly_end)
    counts = Counter(row[-1] for row in monthly)
    coverage = {}
    for key, observations in series.items():
        lower, upper = (daily_start, end) if key in DAILY else (monthly_start, monthly_end)
        dates = sorted(day for day in observations if lower <= day <= upper)
        coverage[key] = {"first": dates[0] if dates else None, "last": dates[-1] if dates else None,
                         "observations": len(dates), "source": f"https://fred.stlouisfed.org/series/{key}"}
    summary = {
        "requested_daily_start": daily_start,
        "requested_daily_end": end,
        "first_correlation_date": next(row[0] for row in rolling if any(v is not None for v in row[5:])),
        "last_common_market_date": rolling[-1][0],
        "daily_change_rows": len(rolling),
        "series_coverage": coverage,
        "growth_threshold_yoy_pct": growth_cutoff,
        "inflation_threshold_yoy_pct": inflation_cutoff,
        "months_by_regime": {regime: counts[regime] for regime in REGIMES},
        "unclassified_months": [row[0] for row in monthly if row[-1] is None],
        "last_classified_month": periods[-1][2],
    }
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "daily_levels.csv", ("date", *DAILY.values()), levels)
    write_csv(output / "rolling_correlations.csv", ("date", *CHANGE_COLUMNS, *pair_names), rolling)
    write_csv(output / "monthly_regimes.csv", ("month", *MONTHLY.values(), "growth_yoy_pct",
                                               "inflation_yoy_pct", "regime"), monthly)
    write_csv(output / "regime_periods.csv", ("regime", "start_month", "end_month", "months"), periods)
    (output / "summary.json").write_text(json.dumps(summary, default=str, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote ten-year analysis to {output.resolve()}")


if __name__ == "__main__":
    main()
