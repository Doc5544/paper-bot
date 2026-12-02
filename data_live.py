"""Free live data. BTC: Kraken public API.  Gold: Yahoo Finance chart API (GC=F gold futures).
No API keys needed. If a source fails, the bot reports it and tries again next hour."""
import time, requests, pandas as pd

UA = {"User-Agent": "Mozilla/5.0 (paper-trading-bot)"}
YAHOO_GOLD = "GC=F"          # gold futures; change to "XAUUSD=X" if you prefer spot (data quality varies)
KRAKEN_PAIR = "XBTUSD"

def _get(url, params=None, tries=4):
    err = "unknown"
    for k in range(tries):
        try:
            r = requests.get(url, params=params, headers=UA, timeout=30)
            if r.status_code == 200:
                return r.json()
            err = f"HTTP {r.status_code}"
        except Exception as e:
            err = str(e)
        time.sleep(4 * (k + 1))
    raise RuntimeError(f"download failed ({err}): {url}")

def _kraken(minutes):
    j = _get("https://api.kraken.com/0/public/OHLC", {"pair": KRAKEN_PAIR, "interval": minutes})
    if j.get("error"):
        raise RuntimeError(f"Kraken error: {j['error']}")
    res = j["result"]
    key = [k for k in res if k != "last"][0]
    df = pd.DataFrame(res[key], columns=["t", "open", "high", "low", "close", "vwap", "volume", "count"])
    df["t"] = pd.to_datetime(df["t"], unit="s")
    return df.set_index("t")[["open", "high", "low", "close"]].astype(float)

def fetch_btc():
    return {"h1": _kraken(60), "h4": _kraken(240), "d1": _kraken(1440)}

def _resample(df, rule):
    out = df.resample(rule).agg({"open": "first", "high": "max", "low": "min", "close": "last"})
    return out.dropna()

def fetch_gold():
    j = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{YAHOO_GOLD}", {"interval": "1h", "range": "730d"})
    r = j["chart"]["result"][0]
    q = r["indicators"]["quote"][0]
    df = pd.DataFrame({"open": q["open"], "high": q["high"], "low": q["low"], "close": q["close"]},
                      index=pd.to_datetime(r["timestamp"], unit="s")).dropna()
    df = df[~df.index.duplicated()]
    return {"h1": df, "h4": _resample(df, "4h"), "d1": _resample(df, "1D")}

def fetch_all(now):
    """Returns (data, errors). data only contains the assets that downloaded successfully."""
    data, errors = {}, {}
    for name, fn in (("GOLD", fetch_gold), ("BTC", fetch_btc)):
        try:
            data[name] = fn()
        except Exception as e:
            errors[name] = str(e)[:200]
    return data, errors
