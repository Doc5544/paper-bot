"""Strategy + paper-trading engine. Works the same on history (replay test) and live."""
import numpy as np, pandas as pd
H1 = pd.Timedelta("1h")
TFD = {"1h": pd.Timedelta("1h"), "4h": pd.Timedelta("4h")}
TFKEY = {"1h": "h1", "4h": "h4"}

def ema(s, n): return s.ewm(span=n, adjust=False).mean()
def atr(df, n):
    pc = df.close.shift()
    tr = np.maximum(df.high - df.low, np.maximum((df.high - pc).abs(), (df.low - pc).abs()))
    return tr.ewm(span=n, adjust=False).mean()

def new_state(balance):
    return dict(balance=balance, peak=balance, positions=[], entered=[], last_bar={}, next_id=1)

# ------------------------------------------------------------------ signals
def build_signals(acfg, data):
    """Return list of signals: dict(sleeve, T, entry_time, atr). T = open time of the signal bar."""
    d1, h4 = data["d1"], data["h4"]
    e10, e30 = ema(d1.close, 10), ema(d1.close, 30)
    dbear = ((e10 < e30) & (d1.close < e30)).shift(1, fill_value=False)   # previous closed day
    dbull = ((e10 > e30) & (d1.close > e30)).shift(1, fill_value=False)
    h4up = (ema(h4.close, 24) > ema(h4.close, 120)).shift(1, fill_value=False)  # previous closed 4h bar
    out = []
    for sl in acfg["sleeves"]:
        df = data[TFKEY[sl["tf"]]]
        c = df.close
        m = pd.Series(True, df.index)
        if sl["ef"]:
            f, s = ema(c, sl["ef"]), ema(c, sl["es"])
            m &= (f > s) if sl["dir"] == 1 else (f < s)
        g = sl["gate"]
        if g in ("dbear", "dbull"):
            gg = dbear if g == "dbear" else dbull
            m &= gg.reindex(df.index.normalize(), method="ffill").fillna(False).astype(bool).values
        elif g == "h4up":
            m &= h4up.reindex(df.index, method="ffill").fillna(False).astype(bool).values
        if sl["dir"] == 1: m &= (c > df.high.rolling(sl["N"]).max().shift())
        else:              m &= (c < df.low.rolling(sl["N"]).min().shift())
        sig = m & ~m.shift(fill_value=False)
        a = atr(df, 12 if sl["tf"] == "4h" else 24)
        for T in df.index[sig.values]:
            if np.isnan(a.loc[T]): continue
            out.append(dict(sleeve=sl["id"], T=T, entry_time=T + TFD[sl["tf"]], atr=float(a.loc[T])))
    return out

# ------------------------------------------------------------------ helpers
def _risk_pct(state, acfg, sleeve_cfg, cfg):
    dd = 1.0 - state["balance"] / state["peak"]
    r = acfg["base_risk"]
    if dd > cfg.DD_THRESHOLD:                     r = acfg["base_risk"] * cfg.DD_MULT
    elif sleeve_cfg["press"] and dd <= cfg.PRESS_WITHIN: r = acfg["press_risk"]
    return r

def _close(state, pos, price, t, reason, acfg, trades):
    d = pos["dir"]
    cost = acfg["cost_abs"] + acfg["cost_bps"] * 1e-4 * pos["entry"]
    R = (d * (price - pos["entry"]) - cost) / pos["sd"]
    pnl = pos["risk_cash"] * R
    state["balance"] += pnl
    state["peak"] = max(state["peak"], state["balance"])
    state["positions"].remove(pos)
    trades.append(dict(id=pos["id"], asset=pos["asset"], sleeve=pos["sleeve"], dir="LONG" if d == 1 else "SHORT",
                       entry_time=str(pos["entry_time"]), exit_time=str(t), entry=round(pos["entry"], 2),
                       exit=round(price, 2), reason=reason, R=round(R, 3), risk_pct=round(pos["risk_pct"], 3),
                       pnl=round(pnl, 2), balance=round(state["balance"], 2)))

def _enter(state, asset, acfg, scfg, sig, price, t, cfg, events):
    key = f"{asset}|{sig['sleeve']}|{sig['T']}"
    if key in state["entered"]: return
    state["entered"].append(key); state["entered"] = state["entered"][-600:]
    rp = _risk_pct(state, acfg, scfg, cfg)
    open_risk = sum(p["risk_pct"] for p in state["positions"] if p["asset"] == asset)
    if open_risk + rp > acfg["max_open_risk"]:
        events.append(f"{t} {asset} sleeve {sig['sleeve']}: signal skipped (open-risk cap)"); return
    sd = scfg["sl"] * sig["atr"]
    d = scfg["dir"]
    pos = dict(id=state["next_id"], asset=asset, sleeve=sig["sleeve"], dir=d, entry_time=t, entry=price,
               sd=sd, stop=price - d * sd, target=price + d * scfg["tp"] * sig["atr"],
               risk_pct=rp, risk_cash=state["balance"] * rp / 100.0,
               exit_time=sig["T"] + (scfg["H"] + 1) * TFD[scfg["tf"]])
    state["next_id"] += 1
    state["positions"].append(pos)
    events.append(f"{t} OPEN {asset} {'LONG' if d==1 else 'SHORT'} sleeve {sig['sleeve']} @ {price:.2f} "
                  f"SL {pos['stop']:.2f} TP {pos['target']:.2f} risk {rp:.2f}%")

# ------------------------------------------------------------------ main loop
def run(state, cfg, data, now, start_mode="now"):
    """data[asset] = dict(h1,h4,d1 DataFrames of OHLC indexed by bar open time, naive UTC).
       Processes every CLOSED 1h bar after state['last_bar'] in order. Returns (trades, events)."""
    trades, events = [], []
    A = {a: cfg.ASSETS[a] for a in data}
    sigs = {a: build_signals(A[a], data[a]) for a in data}
    # map each signal to the first 1h bar at/after its entry time
    by_bar = {a: {} for a in data}
    for a in data:
        idx = data[a]["h1"].index
        for s in sigs[a]:
            p = idx.searchsorted(s["entry_time"])
            if p < len(idx): by_bar[a].setdefault(idx[p], []).append(s)
    closed = {a: data[a]["h1"][data[a]["h1"].index + H1 <= now] for a in data}
    if not isinstance(state.get("last_bar"), dict): state["last_bar"] = {}
    for a in data:
        if len(closed[a]) == 0: continue
        if state["last_bar"].get(a) is None:
            state["last_bar"][a] = str(closed[a].index[-1]) if start_mode == "now" else str(closed[a].index[0] - H1)
            if start_mode == "now": events.append(f"{a}: paper trading started at bar {closed[a].index[-1]}")
    # restore timestamps on positions loaded from json
    for p in state["positions"]:
        for k in ("entry_time", "exit_time"):
            if not isinstance(p[k], pd.Timestamp): p[k] = pd.Timestamp(p[k])
    sleeves = {a: {s["id"]: s for s in A[a]["sleeves"]} for a in A}
    arr = {a: {t: (r.open, r.high, r.low) for t, r in zip(closed[a].index, closed[a].itertuples())} for a in closed}
    todo = sorted((t, a) for a in data if a in state["last_bar"] for t in closed[a].index if t > pd.Timestamp(state["last_bar"][a]))
    for t, a in todo:
        o, h, l = arr[a][t]
        # 1) time exits at the bar open
        for p in [q for q in state["positions"] if q["asset"] == a and t >= q["exit_time"]]:
            _close(state, p, o, t, "time", A[a], trades)
        # 2) new entries at the bar open
        for s in by_bar[a].get(t, []):
            _enter(state, a, A[a], sleeves[a][s["sleeve"]], s, o, t, cfg, events)
        # 3) stops / targets inside the bar (stop checked first)
        for p in [q for q in state["positions"] if q["asset"] == a and q["entry_time"] <= t]:
            d = p["dir"]
            if (d == 1 and l <= p["stop"]) or (d == -1 and h >= p["stop"]):
                _close(state, p, p["stop"], t, "stop", A[a], trades)
            elif (d == 1 and h >= p["target"]) or (d == -1 and l <= p["target"]):
                _close(state, p, p["target"], t, "target", A[a], trades)
        state["last_bar"][a] = str(t)
    # 4) peek: the bar that has just opened (still forming) - take entries at its open price
    for a in data:
        h1 = data[a]["h1"]
        if a not in state["last_bar"]: continue
        for tt in h1.index[h1.index > pd.Timestamp(state["last_bar"][a])][:1]:
            for s in by_bar[a].get(tt, []):
                _enter(state, a, A[a], sleeves[a][s["sleeve"]], s, float(h1.loc[tt, "open"]), tt, cfg, events)
    return trades, events
