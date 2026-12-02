"""Hourly paper-trading run. Reads data/state.json, downloads prices, updates the paper account, writes reports."""
import json, os, sys
from datetime import datetime, timezone
import pandas as pd, numpy as np
import config, engine

DATA = "data"

def load_state():
    p = f"{DATA}/state.json"
    if os.path.exists(p):
        return json.load(open(p))
    return engine.new_state(config.START_BALANCE)

def save_state(st):
    os.makedirs(DATA, exist_ok=True)
    json.dump(st, open(f"{DATA}/state.json", "w"), default=str, indent=1)

def append_csv(path, rows, cols):
    if not rows: return
    df = pd.DataFrame(rows)[cols]
    df.to_csv(path, mode="a", header=not os.path.exists(path), index=False)

TRADE_COLS = ["id","asset","sleeve","dir","entry_time","exit_time","entry","exit","reason","R","risk_pct","pnl","balance"]

def stats_block():
    p = f"{DATA}/trades.csv"
    if not os.path.exists(p): return "No closed trades yet.", None
    t = pd.read_csv(p)
    w = t.R[t.R > 0].sum(); l = -t.R[t.R < 0].sum()
    eq = t.balance
    dd = ((eq.cummax() - eq) / eq.cummax()).max() * 100
    s = (f"Closed trades: **{len(t)}** | win rate **{(t.R>0).mean()*100:.0f}%** | "
         f"profit factor **{(w/l if l>0 else float('nan')):.2f}** | avg R **{t.R.mean():+.2f}** | "
         f"worst drawdown (closed trades) **{dd:.1f}%**")
    return s, t

def write_status(st, data, errors, events, now):
    bal = st["balance"]; ret = (bal / config.START_BALANCE - 1) * 100
    dd = (1 - bal / st["peak"]) * 100
    lines = [f"# Paper trading status", f"_Updated {now:%Y-%m-%d %H:%M} UTC_", "",
             f"**Balance:** ${bal:,.2f}  |  **Return:** {ret:+.1f}%  |  **Drawdown from peak:** {dd:.1f}%", ""]
    s, t = stats_block(); lines += [s, ""]
    lines += ["## Open positions"]
    if st["positions"]:
        lines += ["| Asset | Sleeve | Side | Entry time (UTC) | Entry | Stop | Target | Risk % | Unrealised R |", "|---|---|---|---|---|---|---|---|---|"]
        for p in st["positions"]:
            px = data.get(p["asset"], {}).get("h1")
            ur = ""
            if px is not None and len(px):
                ur = f"{(p['dir']*(float(px.close.iloc[-1])-p['entry']))/p['sd']:+.2f}"
            lines.append(f"| {p['asset']} | {p['sleeve']} | {'LONG' if p['dir']==1 else 'SHORT'} | {p['entry_time']} | "
                         f"{p['entry']:.2f} | {p['stop']:.2f} | {p['target']:.2f} | {p['risk_pct']:.2f} | {ur} |")
    else:
        lines.append("None")
    lines += ["", "## Last 10 closed trades"]
    if t is not None and len(t):
        lines += ["| Exit time | Asset | Sleeve | Side | R | P&L $ | Why |", "|---|---|---|---|---|---|---|"]
        for r in t.tail(10).iloc[::-1].itertuples():
            lines.append(f"| {r.exit_time} | {r.asset} | {r.sleeve} | {r.dir} | {r.R:+.2f} | {r.pnl:+,.2f} | {r.reason} |")
    else:
        lines.append("None yet")
    lines += ["", "## Data health"]
    for a in ("GOLD", "BTC"):
        if a in errors:
            lines.append(f"- {a}: PROBLEM - {errors[a]}")
        elif a in data:
            last = data[a]["h1"].index[-1]
            lines.append(f"- {a}: latest 1h bar {last} UTC")
    if events:
        lines += ["", "## This run"] + [f"- {e}" for e in events]
    open("STATUS.md", "w").write("\n".join(lines) + "\n")

def main(fetch=None, now=None):
    now = now or pd.Timestamp(datetime.now(timezone.utc).replace(tzinfo=None))
    if fetch is None:
        import data_live; fetch = data_live.fetch_all
    st = load_state()
    data, errors = fetch(now)
    trades, events = ([], [])
    if data:
        trades, events = engine.run(st, config, data, now)
    for a, e in errors.items():
        events.append(f"{a} data download failed: {e}")
    save_state(st)
    append_csv(f"{DATA}/trades.csv", trades, TRADE_COLS)
    # equity line (balance + unrealised)
    unreal = 0.0
    for p in st["positions"]:
        px = data.get(p["asset"], {}).get("h1")
        if px is not None and len(px):
            unreal += p["risk_cash"] * (p["dir"] * (float(px.close.iloc[-1]) - p["entry"])) / p["sd"]
    append_csv(f"{DATA}/equity.csv", [dict(time=str(now), balance=round(st["balance"], 2),
               equity=round(st["balance"] + unreal, 2), open_positions=len(st["positions"]))],
               ["time", "balance", "equity", "open_positions"])
    write_status(st, data, errors, events, now)
    print("\n".join(events) or "no events")
    if errors and not data:
        sys.exit(1)

if __name__ == "__main__":
    main()
