#!/usr/bin/env python3
"""Build wealth.json from an anchor list of net worths, adjusted by share price moves.

Python 3 standard library only. See README.md.
"""
import argparse
import datetime as dt
import json
import os
import sys
import tempfile
import time
import urllib.request

USER_AGENT = "wealth-feed-client/1.0"
REQUEST_DELAY_SECONDS = 1.0
HERE = os.path.dirname(os.path.abspath(__file__))


def fetch_prices(ticker):
    """Return [(date, close), ...] sorted ascending, about two years of daily closes.

    This is the ONLY place that talks to a price source; swap it out here.
    Raises on any failure (the caller turns that into a warning).
    """
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%s?range=2y&interval=1d"
           % urllib.request.quote(ticker))
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.load(resp)
    result = data["chart"]["result"][0]
    closes = result["indicators"]["quote"][0]["close"]
    offset = result.get("meta", {}).get("gmtoffset", 0)
    rows = []
    for ts, close in zip(result["timestamp"], closes):
        if close is None:
            continue
        day = dt.datetime.fromtimestamp(ts + offset, dt.timezone.utc).date()
        rows.append((day, float(close)))
    rows.sort()
    if not rows:
        raise ValueError("no price rows")
    return rows


def _close_on_or_before(rows, day):
    found = None
    for d, c in rows:
        if d <= day:
            found = c
        else:
            break
    return found


def _years_back(day, years=1):
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # Feb 29
        return day.replace(year=day.year - years, day=28)


def _seconds(a, b):
    return (b - a).days * 86400.0


def load_people(path):
    """Load and validate people.json. Raises ValueError on any problem."""
    try:
        with open(path, "r", encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        raise ValueError("cannot read %s: %s" % (path, e))
    if not isinstance(doc, dict) or not isinstance(doc.get("people"), list) or not doc["people"]:
        raise ValueError("people.json must contain a non-empty 'people' list")
    seen = set()
    for p in doc["people"]:
        if not isinstance(p, dict):
            raise ValueError("person entry is not an object")
        for key in ("id", "name", "source"):
            if not isinstance(p.get(key), str) or not p[key]:
                raise ValueError("person missing string field '%s'" % key)
        if p["id"] in seen:
            raise ValueError("duplicate id %s" % p["id"])
        seen.add(p["id"])
        nw = p.get("anchorNetWorth")
        if isinstance(nw, bool) or not isinstance(nw, (int, float)) or nw <= 0:
            raise ValueError("%s: anchorNetWorth must be a positive number" % p["id"])
        try:
            p["_anchorDate"] = dt.date.fromisoformat(p.get("anchorDate"))
        except (TypeError, ValueError):
            raise ValueError("%s: anchorDate must be YYYY-MM-DD" % p["id"])
        share = p.get("tickerShare")
        if p.get("ticker") is not None:
            if not isinstance(p["ticker"], str) or not p["ticker"]:
                raise ValueError("%s: bad ticker" % p["id"])
            if isinstance(share, bool) or not isinstance(share, (int, float)):
                raise ValueError("%s: tickerShare required with ticker" % p["id"])
        ya = p.get("yearAgoNetWorth")
        if ya is not None and (isinstance(ya, bool) or not isinstance(ya, (int, float))):
            raise ValueError("%s: yearAgoNetWorth must be a number or null" % p["id"])
    return doc["people"]


def build(people, price_fn=None, today=None, warn=None):
    """Return the output document. price_fn(ticker) -> [(date, close)]; None means offline."""
    today = today or dt.datetime.now(dt.timezone.utc).date()
    warn = warn or (lambda m: print("warning: " + m, file=sys.stderr))
    cache = {}
    entries = []
    latest_dates = []
    anchor_dates = []
    for p in people:
        anchor = float(p["anchorNetWorth"])
        anchor_date = p["_anchorDate"] if "_anchorDate" in p else dt.date.fromisoformat(p["anchorDate"])
        anchor_dates.append(anchor_date)
        ticker = p.get("ticker")
        share = p.get("tickerShare") or 0.0
        net = anchor
        rows = None
        if price_fn is not None and ticker:
            try:
                if ticker not in cache:
                    cache[ticker] = price_fn(ticker)
                rows = cache[ticker]
                if not rows:
                    raise ValueError("empty price data")
            except Exception as e:  # one bad ticker must not fail the run
                warn("price fetch failed for %s (%s): keeping anchor value for %s"
                     % (ticker, e, p["id"]))
                rows = None
        latest = None
        if rows:
            base = _close_on_or_before(rows, anchor_date)
            if base is None or base <= 0:
                warn("no %s price on or before %s: keeping anchor value for %s"
                     % (ticker, anchor_date, p["id"]))
                rows = None
            else:
                latest_date, latest = rows[-1]
                latest_dates.append(latest_date)
                net = anchor * (1 + share * (latest / base - 1))
        as_of_for_person = rows[-1][0] if rows else None
        entries.append((p, net, rows, as_of_for_person, anchor_date))

    # The date the figures actually describe: the newest share price used, or, with no prices
    # (offline, or every fetch failed), the newest anchor figure. Never the run date, which
    # would make months-old figures look current. Never later than today either.
    if latest_dates:
        as_of = max(latest_dates)
    elif anchor_dates:
        as_of = max(anchor_dates)
    else:
        as_of = today
    as_of = min(as_of, today)
    out = []
    for p, net, rows, _, anchor_date in entries:
        per_second = 0.0
        ya = p.get("yearAgoNetWorth")
        if ya is not None:
            span = _seconds(_years_back(anchor_date), as_of)
            if span > 0:
                per_second = (net - float(ya)) / span
        elif rows:
            then = _close_on_or_before(rows, _years_back(as_of))
            if then:
                change = rows[-1][1] / then - 1
                span = _seconds(_years_back(as_of), as_of)
                per_second = (p.get("tickerShare") or 0.0) * change * net / span
        out.append({
            "id": p["id"], "name": p["name"], "source": p["source"],
            "netWorth": int(round(net)), "perSecond": round(per_second, 2),
        })
    out.sort(key=lambda e: -e["netWorth"])
    for i, e in enumerate(out, 1):
        e["rank"] = i
    people_out = [{"id": e["id"], "rank": e["rank"], "name": e["name"], "source": e["source"],
                   "netWorth": e["netWorth"], "perSecond": e["perSecond"]} for e in out]
    return {"asOf": as_of.isoformat(), "people": people_out}


def write_atomic(path, doc):
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=d, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write('{\n  "asOf": %s,\n  "people": [\n' % json.dumps(doc["asOf"]))
            f.write(",\n".join("    " + json.dumps(p, ensure_ascii=False) for p in doc["people"]))
            f.write("\n  ]\n}\n")
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.remove(tmp)
        raise


def polite_fetch(ticker, _state={"n": 0}):
    if _state["n"]:
        time.sleep(REQUEST_DELAY_SECONDS)
    _state["n"] += 1
    return fetch_prices(ticker)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--people", default=os.path.join(HERE, "people.json"))
    ap.add_argument("--out", default=os.path.join(HERE, "out", "wealth.json"))
    ap.add_argument("--offline", action="store_true", help="no network; anchor values only")
    args = ap.parse_args(argv)
    try:
        people = load_people(args.people)
    except ValueError as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    doc = build(people, None if args.offline else polite_fetch)
    write_atomic(args.out, doc)
    print("wrote %s (%d people, asOf %s)" % (args.out, len(doc["people"]), doc["asOf"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
