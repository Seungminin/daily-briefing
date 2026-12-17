"""Keyless market collection. Errors remain missing, never substitute a proxy."""
import concurrent.futures
import csv
import datetime as dt
import io
import json
import re
import urllib.parse
import urllib.request
from .common import KST, ROOT, atomic_json, now

YAHOO = [
    ("KOSPI", "^KS11", "pt"), ("KOSDAQ", "^KQ11", "pt"),
    ("S&P 500", "^GSPC", "pt"), ("NASDAQ", "^IXIC", "pt"),
    ("Dow Jones", "^DJI", "pt"), ("Nikkei 225", "^N225", "pt"),
    ("Hang Seng", "^HSI", "pt"), ("USD/KRW", "KRW=X", "KRW/USD"),
    ("USD/JPY", "JPY=X", "JPY/USD"), ("USD/CNY", "CNY=X", "CNY/USD"),
    ("EUR/USD", "EURUSD=X", "USD/EUR"), ("VIX", "^VIX", "pt"),
    ("Dollar Index", "DX-Y.NYB", "pt"),
    ("WTI", "CL=F", "USD/barrel; front-month futures"),
    ("Brent", "BZ=F", "USD/barrel; front-month futures"),
    ("Gold", "GC=F", "USD/troy oz; front-month futures"),
]
FRED = [("US Treasury 2Y", "DGS2"), ("US Treasury 10Y", "DGS10"),
        ("US Policy Lower", "DFEDTARL"), ("US Policy Upper", "DFEDTARU")]
INDICATORS = [x[0] for x in YAHOO] + [x[0] for x in FRED] + ["Korea Base Rate"]


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 DailyBriefing/1.0"})
    with urllib.request.urlopen(req, timeout=25) as response:
        return response.read().decode("utf-8")


def yahoo(indicator, symbol, unit, cutoff):
    endpoint = "https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol, safe="") + "?range=1mo&interval=1d"
    raw = json.loads(get(endpoint))
    result = raw["chart"]["result"][0]
    meta = result["meta"]
    quotes = result["indicators"]["quote"][0]["close"]
    points = [(int(t), float(v)) for t, v in zip(result["timestamp"], quotes) if v is not None and t <= cutoff.timestamp()]
    # Daily bars are tagged with session OPEN time; use quote timestamp for live
    # observations and session CLOSE time for settled bars, never mislabel open.
    regular_time = int(meta.get("regularMarketTime", 0))
    regular_price = meta.get("regularMarketPrice")
    if regular_price is not None and 0 < regular_time <= cutoff.timestamp():
        from zoneinfo import ZoneInfo
        exchange_zone = ZoneInfo(meta.get("exchangeTimezoneName", "UTC"))
        previous_points = [(t, v) for t, v in points if dt.datetime.fromtimestamp(t, exchange_zone).date() < dt.datetime.fromtimestamp(regular_time, exchange_zone).date()]
        latest = (regular_time, float(regular_price))
        previous = previous_points[-1] if previous_points else None
        status = "Latest quote; delayed where provider applies"
    else:
        if len(points) < 2:
            raise ValueError("Insufficient eligible observations")
        # Provider timestamp is the session label, not the precise closing time.
        latest, previous = points[-1], points[-2]
        status = "Daily close; timestamp is session label"
    return {"indicator": indicator, "value": latest[1],
            "previous_value": previous[1] if previous else None,
            "observed_at": dt.datetime.fromtimestamp(latest[0], KST).isoformat(),
            "previous_observed_at": dt.datetime.fromtimestamp(previous[0], KST).isoformat() if previous else None,
            "unit": unit, "source": "Yahoo Finance",
            "source_url": "https://finance.yahoo.com/quote/" + urllib.parse.quote(symbol, safe="") + "/",
            "instrument": symbol, "status": status,
            "history": [{"observed_at": dt.datetime.fromtimestamp(t,KST).date().isoformat(), "value": v,
                         "status": "Daily bar; session date"} for t,v in points
                        if dt.datetime.fromtimestamp(t,KST).date()<dt.datetime.fromtimestamp(latest[0],KST).date()][-20:]}


def fred(indicator, series, cutoff):
    start = (cutoff.date() - dt.timedelta(days=45)).isoformat()
    endpoint = "https://fred.stlouisfed.org/graph/fredgraph.csv?" + urllib.parse.urlencode({"id": series, "cosd": start, "coed": cutoff.date().isoformat()})
    values = []
    for row in csv.reader(io.StringIO(get(endpoint))):
        if len(row) != 2:
            continue
        try:
            date = dt.date.fromisoformat(row[0])
            value = float(row[1])
        except ValueError:
            continue
        # Daily values have no observation clock. Label end of day in the US
        # Eastern timezone, and exclude not-yet-ended days at the KST cutoff.
        from zoneinfo import ZoneInfo
        if date <= cutoff.astimezone(ZoneInfo("America/New_York")).date():
            values.append((date, value))
    if len(values) < 2:
        raise ValueError("Insufficient FRED observations")
    latest, previous = values[-1], values[-2]
    return {"indicator": indicator, "value": latest[1], "previous_value": previous[1],
            "observed_at": latest[0].isoformat(), "previous_observed_at": previous[0].isoformat(),
            "unit": "%", "source": "FRED / Federal Reserve", "source_url": "https://fred.stlouisfed.org/series/" + series,
            "instrument": series, "status": "Date-only observation in US Eastern source calendar; release lag/revision applies"}


def collect_market(as_of=None):
    cutoff = dt.datetime.fromisoformat(as_of) if as_of else now()
    if cutoff.tzinfo is None:
        raise ValueError("as_of requires timezone")
    tasks = [(x[0], yahoo, (*x, cutoff)) for x in YAHOO]
    tasks += [(name, fred, (name, series, cutoff)) for name, series in FRED]
    rows, errors = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        pending = {pool.submit(fn, *args): name for name, fn, args in tasks}
        for future in concurrent.futures.as_completed(pending):
            name = pending[future]
            try:
                rows.append(future.result())
            except Exception as exc:
                errors.append({"indicator": name, "error": type(exc).__name__ + ": " + str(exc)[:160]})
    # Korea base rate is verified from BOK by the editorial AI rather than guessed from a
    # different interest-rate series. It can be supplied as a verified override.
    errors.append({"indicator": "Korea Base Rate", "error": "Requires current BOK decision/history verification"})
    rows.sort(key=lambda row: INDICATORS.index(row["indicator"]))
    output = {"briefing_date": cutoff.astimezone(KST).date().isoformat(), "as_of": cutoff.isoformat(),
              "market": rows, "collection_errors": errors}
    target = ROOT / "data" / "raw" / (output["briefing_date"] + "-market.json")
    atomic_json(target, output)
    return output
