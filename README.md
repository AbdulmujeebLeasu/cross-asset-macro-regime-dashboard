# U.S. cross-asset correlations and macro regimes

Run with Python 3.10 or later and internet access. The script uses the standard library and downloads public FRED CSVs without an API key.

```powershell
python macro_regimes.py --end 2026-12-15 --output output
```

Omit `--end` to use today's date. The end date bounds observation dates. FRED supplies current-vintage values, so historical observations and thresholds can change after revisions.

## Daily market data

The script requests the trailing decade and any available earlier observations needed for the rolling window. It calculates S&P 500 price returns and basis-point changes in the 10-year Treasury yield, Moody's Baa spread over the 10-year Treasury yield, and the 10-year breakeven inflation rate. Each change spans consecutive dates with observations in all four series. Each rolling Pearson coefficient uses 60 such changes. Missing observations stay blank in the levels file. The breakeven rate measures market-implied inflation. Both the Baa spread and breakeven are constructed using Treasury yields, which can contribute to their correlations with the 10-year yield.

[S&P 500](https://fred.stlouisfed.org/series/SP500) · [10-year Treasury](https://fred.stlouisfed.org/series/DGS10) · [Baa spread](https://fred.stlouisfed.org/series/BAA10Y) · [10-year breakeven](https://fred.stlouisfed.org/series/T10YIE)

## Monthly macro regimes

The script covers the 120 completed calendar months preceding the end date's month. It computes year-over-year growth in industrial production and year-over-year inflation in headline CPI, both seasonally adjusted. Each measure is High when it meets or exceeds its median across months with both rates available. The four regimes combine the two High/Low labels. A missing current or year-ago observation leaves the affected rate blank, and any missing rate leaves the month unclassified. The reference-month labels use full-sample thresholds and revised data, which makes them retrospective. Episode dates identify the first and last reference month, inclusive.

[Industrial production](https://fred.stlouisfed.org/series/INDPRO) · [Headline CPI](https://fred.stlouisfed.org/series/CPIAUCSL)

## Output files

- `daily_levels.csv` contains source levels on the union of observation dates.
- `rolling_correlations.csv` contains daily returns and changes along with all six rolling correlation pairs.
- `monthly_regimes.csv` contains monthly source levels, year-over-year rates, and regime labels.
- `regime_periods.csv` groups consecutive months in the same regime.
- `summary.json` records observed coverage, thresholds, regime counts, and unclassified months.
