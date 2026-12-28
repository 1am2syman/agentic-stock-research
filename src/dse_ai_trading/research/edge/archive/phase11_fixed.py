import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from dse_ai_trading.research.edge.phase11_exit import EXITS, market, replay

p = Path(sys.argv[1])
prices, cap, factors, weak, days, regimes, tape = market(p)
names = np.load(p / "market.npz")["names"].tolist()
dmap = dict(zip(days, range(len(days)), strict=False))
trades = pd.read_csv(p / "trades.csv")
t = trades[(trades["mode"] == "time") & (trades.case == "base")].copy()
u = pd.read_csv(p / "positions.csv")
t = pd.concat([t, u[(u["mode"] == "time") & (u.case == "base")]])
# Isolate one reference bid at a time. Give every exit the same size and dates.
rows = []
for style, g in t.groupby("style"):
    for r in g.itertuples():
        i = dmap[r.signal]
        j = names.index(r.ticker)
        stop = min(len(days), i + 122)
        row = SimpleNamespace(
            ticker=r.ticker, date=r.signal, j=0, atr=r.atr, regime=r.regime
        )
        for mode in EXITS:
            for end in [stop, len(days)]:
                a = cap[j : j + 1, i:end].copy()
                a[0, 1] = r.qty
                env = (
                    prices[j : j + 1, i:end],
                    a,
                    factors[j : j + 1, i:end],
                    weak[j : j + 1, i:end],
                    days[i:end],
                    regimes[i:end],
                    None,
                )
                path, f, opened = replay(env, {0: [row]}, style, mode, "base")
                if len(f) or end == len(days):
                    break
            assert (f.qty.iloc[0] if len(f) else opened[0]["qty"]) == r.qty
            net = 100 * (path.nav.iloc[-1] - 1e6) / r.paid
            if mode == "time" and np.isfinite(float(str(r.net))):
                assert abs(net - r.net) < 1e-6
            rows.append((style, r.ticker, r.entry, mode, net, len(opened)))
    print(style, len(rows), flush=True)
x = pd.DataFrame(rows, columns=["style", "ticker", "entry", "mode", "net", "open"])
x.to_csv(p / "fixed.csv", index=False)
# Match the original publication step, which read the saved trade ledger.
saved = pd.read_csv(p / "fixed.csv")
saved.groupby(["style", "mode"]).net.agg(["size", "mean", "median"]).to_csv(
    p / "fixed_summary.csv"
)
v = x.pivot(index=["style", "ticker", "entry"], columns="mode", values="net")
print(v.groupby(level=0).mean().round(2).to_string())
print(v.sub(v.time, axis=0).mean())
