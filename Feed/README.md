# Wealth feed

A free, serverless daily job. It reads `Feed/people.json` (an anchor list of the
richest people), adjusts each net worth by the move of their main share holding,
and publishes one small JSON file (`wealth.json`) that the app downloads.
Python 3 standard library only.

## Formula

- `netWorth = anchorNetWorth * (1 + tickerShare * (latestClose / closeOnOrBeforeAnchorDate - 1))`.
  With no ticker, no price data, a failed fetch, or `--offline`: the anchor value is kept.
- `perSecond`: if `yearAgoNetWorth` is known, `(netWorth - yearAgoNetWorth)` divided by the
  seconds from (`anchorDate` minus one year) to `asOf`; else the ticker's one-year price
  change * `tickerShare` * `netWorth` per second; else 0. May be negative.
- `rank` is 1.. by `netWorth` descending. `asOf` is the date of the latest price used
  (today, UTC, in offline mode).
- A failed ticker only prints a warning. Missing or invalid `people.json` exits non-zero and
  leaves any existing output untouched.

## Run locally

    python3 Feed/build_feed.py                 # fetches prices, writes Feed/out/wealth.json
    python3 Feed/build_feed.py --offline       # no network
    python3 Feed/build_feed.py --people X.json --out Y.json
    python3 -m unittest discover -s Feed -p 'test_*.py'

## Turn it on

1. Push the repo to GitHub.
2. Settings > Pages > Source: **GitHub Actions**.
3. Run the "Wealth feed" workflow once via "Run workflow"; after that it runs on weekdays at 22:30 UTC.

The file is then at `https://<user>.github.io/<repo>/wealth.json`
(for a user/org site repo named `<user>.github.io`: `https://<user>.github.io/wealth.json`).

## Price source: what was verified (2026-11-12) and what was not

- `fetch_prices()` in `build_feed.py` is the single place that talks to a source.
- **Stooq** (`https://stooq.com/q/d/l/?s=tsla.us&i=d`): with curl it returned HTTP 200 but only a
  JavaScript proof-of-work "verify your browser" page, no CSV. A script cannot use it without
  bypassing that bot check, which I did not do. Its terms page was not found at the URL I tried,
  so Stooq's terms are unverified. Not used.
- **Yahoo Finance chart endpoint** (`query1.finance.yahoo.com/v8/finance/chart/TSLA`, no key):
  returned real daily closes today (252 rows for one year). It is an unofficial, undocumented
  endpoint and may change or be blocked at any time, including from GitHub's runners (not tested
  there). Yahoo's Terms of Service (legal.yahoo.com) prohibit accessing or collecting data from
  its services by automated means such as scrapers or robots without prior permission, and
  nothing I found grants such permission. Daily use by a public project may therefore breach the terms.
- Courtesy: one request per ticker, 1 s delay, generic User-Agent `wealth-feed-client/1.0`.
- Not verified: licensing for redistributing derived figures; accuracy of the net worth anchors.

**The choice of price source needs the owner's sign-off before public release.** Swap it by
replacing `fetch_prices(ticker)`, which must return `[(date, close), ...]` sorted ascending
or raise.
