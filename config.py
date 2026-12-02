"""Paper-trading configuration. Edit values here if you want to change risk or costs."""
START_BALANCE = 10000.0          # one shared paper account for both assets (USD)

# --- risk rules (same as the MT5 EA) ---
DD_THRESHOLD = 0.08              # halve risk when balance is >8% below its peak
DD_MULT      = 0.5
PRESS_WITHIN = 0.02              # sleeve A risk is "pressed" when within 2% of peak

def sleeve(id, tf, dir, N, ef, es, gate, sl, tp, H, press=False):
    return dict(id=id, tf=tf, dir=dir, N=N, ef=ef, es=es, gate=gate, sl=sl, tp=tp, H=H, press=press)

ASSETS = {
    "GOLD": dict(
        base_risk=1.0, press_risk=2.0, max_open_risk=8.0,   # % of balance
        cost_abs=0.30, cost_bps=0.0,                         # round-trip cost: $0.30 per oz
        sleeves=[
            sleeve("A", "4h", +1,  30, 24, 120, None,   1.5, 6.0,  60, press=True),
            sleeve("B", "4h", -1,  20, 12,  48, "dbear",1.5, 3.0,  36),
            sleeve("C", "1h", +1,  20,  0,   0, "h4up", 2.0, 8.0,  96),
        ]),
    "BTC": dict(
        base_risk=0.5, press_risk=1.0, max_open_risk=8.0,
        cost_abs=0.0, cost_bps=6.0,                          # round-trip cost: 6 basis points
        sleeves=[
            sleeve("A", "4h", +1, 150, 24, 120, None,   1.0, 8.0, 120, press=True),
            sleeve("D", "4h", +1,  30, 24, 120, "dbull",1.0, 4.0,  60),
            sleeve("C", "1h", +1,  80,  0,   0, "h4up", 1.0, 6.0,  48),
        ]),
}
