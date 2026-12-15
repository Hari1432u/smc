"""
20 EMA pullback BUY scanner for all NSE + BSE stocks.

Rule
 1. Setup candle: opens below 20 EMA and closes above it.
 2. A later candle is red and still closes above 20 EMA
    (this is the FIRST red candle after setup; every candle in between
    also closes above 20 EMA).
 3. Buy at the next candle's open.
 4. Stop loss = 20 EMA (of the red candle) - 2.  Target = entry + 3 x risk.

Install:  pip install yfinance pandas requests
Run:      python ema20_scanner.py                 (daily)
          python ema20_scanner.py --interval 1h   (or 15m, 1wk)
"""
import argparse
import io
import time
from datetime import datetime, timedelta, timezone

import pandas as pd
import requests
import yfinance as yf

SCRIP_URL = "https://images.dhan.co/api-data/api-scrip-master.csv"
NSE_SERIES = {"EQ", "BE", "SM", "ST"}
BSE_SERIES = {"A", "B", "T", "X", "XT", "M", "MT", "Z", "P", "MS"}
PERIOD = {"15m": "60d", "1h": "180d", "1d": "2y", "1wk": "5y"}
IST = timezone(timedelta(hours=5, minutes=30))


def load_symbols(exchange):
    """Return Yahoo tickers. BSE duplicates of NSE stocks are skipped."""
    text = requests.get(SCRIP_URL, timeout=60).text
    df = pd.read_csv(io.StringIO(text), low_memory=False)
    eq = df[(df.SEM_INSTRUMENT_NAME == "EQUITY") & (df.SEM_SEGMENT == "E")]

    def names(exch, series):
        rows = eq[(eq.SEM_EXM_EXCH_ID == exch) & eq.SEM_SERIES.isin(series)]
        symbols = rows.SEM_TRADING_SYMBOL.dropna().astype(str).str.strip()
        return sorted({s for s in symbols if "NSETEST" not in s})

    nse, bse = names("NSE", NSE_SERIES), names("BSE", BSE_SERIES)
    tickers = []
    if exchange in ("nse", "both"):
        tickers += [s + ".NS" for s in nse]
    if exchange in ("bse", "both"):
        skip = set(nse) if exchange == "both" else set()
        tickers += [s + ".BO" for s in bse if s not in skip]
    return tickers


def candle_end(start, interval):
    close = start.replace(hour=15, minute=30, second=0, microsecond=0)
    if interval == "1d":
        return close
    if interval == "1wk":
        return close + timedelta(days=4 - start.weekday())
    minutes = 15 if interval == "15m" else 60
    return min(start + timedelta(minutes=minutes), close)


def find_signal(df, interval, now):
    """df: Open, High, Low, Close, Volume. now: naive IST datetime."""
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if df.empty:
        return None

    live = None  # candle still forming: only its open is usable
    if candle_end(df.index[-1].to_pydatetime(), interval) > now:
        live, df = df.iloc[-1], df.iloc[:-1]
    if len(df) < 60:
        return None

    o, c = df.Open.values, df.Close.values
    e = df.Close.ewm(span=20, adjust=False).mean().values
    last = len(df) - 1

    for r in (last, last - 1):
        if not (c[r] < o[r] and c[r] > e[r]):  # red, closes above EMA
            continue
        setup = None
        for j in range(r - 1, max(r - 30, 0), -1):
            if c[j] <= e[j]:
                break
            if o[j] < e[j]:
                setup = j
                break
            if c[j] < o[j]:  # an earlier red candle came first
                break
        if setup is None:
            continue

        sl = e[r] - 2
        if r < last:
            entry, status = o[r + 1], "TRIGGERED"
            after = df.iloc[r + 1:]
            if after.Low.min() <= sl or after.High.max() >= entry + 3 * (entry - sl):
                continue  # trade already over
        elif live is not None:
            entry, status = float(live.Open), "TRIGGERED"
        else:
            entry, status = c[r], "BUY NEXT OPEN"

        risk = entry - sl
        if risk <= 0:  # gapped below the stop
            continue
        return {
            "status": status,
            "setup_candle": df.index[setup],
            "red_candle": df.index[r],
            "ema20": round(float(e[r]), 2),
            "entry": round(float(entry), 2),
            "stop_loss": round(float(sl), 2),
            "target": round(float(entry + 3 * risk), 2),
            "risk_pct": round(float(risk / entry * 100), 2),
        }
    return None


def scan(exchange="both", interval="1d", min_price=20, min_volume=50000,
         progress=None):
    """Return (signals, stocks_without_data, total_stocks)."""
    tickers = load_symbols(exchange)
    now = datetime.now(IST).replace(tzinfo=None)
    results, no_data = [], 0

    for i in range(0, len(tickers), 100):
        batch = tickers[i:i + 100]
        try:
            data = yf.download(batch, period=PERIOD[interval],
                               interval=interval, group_by="ticker",
                               auto_adjust=False, progress=False, threads=True)
        except Exception as ex:
            print(f"Batch {i} failed: {ex}")
            no_data += len(batch)
            continue

        for t in batch:
            try:
                df = data[t].dropna(how="all")
                if df.empty:
                    no_data += 1
                    continue
                if df.index.tz is not None:
                    df.index = df.index.tz_convert("Asia/Kolkata").tz_localize(None)
                if df.Close.iloc[-1] < min_price:
                    continue
                if df.Volume.tail(20).mean() < min_volume:
                    continue
                sig = find_signal(df, interval, now)
                if sig:
                    results.append({"symbol": t, **sig})
            except KeyError:
                no_data += 1
        if progress:
            progress(min(i + 100, len(tickers)), len(tickers), len(results))
        time.sleep(1)

    results.sort(key=lambda r: (r["status"], r["risk_pct"]))
    return results, no_data, len(tickers)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exchange", choices=["nse", "bse", "both"], default="both")
    ap.add_argument("--interval", choices=list(PERIOD), default="1d")
    ap.add_argument("--min-price", type=float, default=20)
    ap.add_argument("--min-volume", type=float, default=50000,
                    help="average volume of last 20 candles")
    args = ap.parse_args()

    results, no_data, total = scan(
        args.exchange, args.interval, args.min_price, args.min_volume,
        progress=lambda done, n, found: print(f"{done}/{n}  signals: {found}"))

    print(f"\nNo data for {no_data} of {total} stocks.")
    if not results:
        print("No signals found.")
        return
    out = pd.DataFrame(results)
    name = f"signals_{args.interval}_{datetime.now(IST):%Y%m%d_%H%M}.csv"
    out.to_csv(name, index=False)
    print(out.to_string(index=False))
    print(f"\nSaved to {name}")


if __name__ == "__main__":
    main()
