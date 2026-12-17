"""
Simulazione di portafoglio MESE PER MESE (limite posizioni sovrapposte = 20) e rottura per regime.

Input:
  reports/portfolio_sim.json           trade con entry_ts/exit_ts/pnl_bps (B-60m sep30, mesi separati)
  reports/regime_breakdown_60m_sep30.json  regime per coppia-mese (ret_pct, er, vol_h)

Capitale: 100 EUR per ogni finestra (ogni mese riparte da 100 EUR; ogni regime riparte da 100 EUR).
Allocazione per trade: equity / max_open  (max_open = 20).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from portfolio_sim import simulate  # noqa: E402

MONTHS = ["2025-09", "2026-02", "2026-08", "2026-11"]


def classify(ret_pct: float) -> str:
    if ret_pct >= 5.0:
        return "rialzo"
    if ret_pct <= -5.0:
        return "ribasso"
    return "laterale"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--max-open", type=int, default=20)
    ap.add_argument("--sim", default=str(ROOT / "reports" / "portfolio_sim.json"))
    ap.add_argument("--regime", default=str(ROOT / "reports" / "regime_breakdown_60m_sep30.json"))
    ap.add_argument("--months", default=",".join(MONTHS))
    ap.add_argument("--out", default=str(ROOT / "reports" / "monthly_portfolio_breakdown.json"))
    args = ap.parse_args()
    MONTHS[:] = [m.strip() for m in args.months.split(",") if m.strip()]

    sim = json.loads(Path(args.sim).read_text(encoding="utf-8"))
    events = sim["events"]
    rows = json.loads(Path(args.regime).read_text(encoding="utf-8"))

    # regime del mese = lettura BTC (come regime_breakdown.py)
    btc = {r["month"]: r for r in rows if r["symbol"] == "BTCUSDT"}
    vols = [b["vol_h"] for b in btc.values()]
    vol_med = statistics.median(vols)

    def mreg(m: str) -> dict:
        b = btc.get(m, {})
        return {"dir": classify(b.get("ret_pct", 0.0)),
                "vol": "vol_alta" if b.get("vol_h", 0) >= vol_med else "vol_bassa",
                "eff": "efficiente" if b.get("er", 0) >= 0.10 else "rumoroso",
                "btc_ret": b.get("ret_pct", 0.0), "btc_er": b.get("er", 0.0), "btc_vol": b.get("vol_h", 0.0)}

    print(f"=== B-60m sep30 — portafoglio {args.capital:.0f} EUR, max {args.max_open} posizioni — mese per mese ===\n")
    print(f"{'Mese':<9} {'dir':<9} {'vol':<10} {'eff':<11} {'BTCret':>7} {'er':>5} {'trade':>5} {'eseg':>5} {'salt':>4} "
          f"{'equity':>8} {'ret%':>7} {'DD%':>6}")
    print("-" * 100)
    res_month = []
    for m in MONTHS:
        ev = [t for t in events if t.get("month") == m]
        r = simulate(ev, args.capital, args.max_open)
        rg = mreg(m)
        res_month.append({"month": m, **rg, **r,
                          "pnl_bps_sum": round(sum(t["pnl_bps"] for t in ev), 1),
                          "win_rate": round(100.0 * sum(1 for t in ev if t["pnl_bps"] > 0) / max(1, len(ev)), 1)})
        print(f"{m:<9} {rg['dir']:<9} {rg['vol']:<10} {rg['eff']:<11} {rg['btc_ret']:>+6.1f}% {rg['btc_er']:>5.2f} "
              f"{len(ev):>5} {r['taken']:>5} {r['skipped']:>4} {r['final_equity']:>8.2f} {r['ret_pct']:>6.2f}% {r['max_dd_pct']:>5.1f}")

    # aggregati per regime: si concatenano i mesi del gruppo e si simula da 100 EUR
    def group(label: str, months: list[str]) -> None:
        ev = [t for t in events if t.get("month") in months]
        if not ev:
            print(f"{label:<22} nessun trade")
            return
        ev = sorted(ev, key=lambda t: (t["entry_ts"], t["sym"]))
        r = simulate(ev, args.capital, args.max_open)
        print(f"{label:<22} {','.join(months):<30} trade {len(ev):>3} eseg {r['taken']:>3} "
              f"equity {r['final_equity']:>7.2f}  ret {r['ret_pct']:>+6.2f}%  DD {r['max_dd_pct']:>5.1f}%")

    print("\n=== Aggregato per regime (mesi concatenati, 100 EUR, max 20 posizioni) ===")
    for key, vals in (("dir", ["rialzo", "ribasso", "laterale"]), ("vol", ["vol_alta", "vol_bassa"]),
                      ("eff", ["efficiente", "rumoroso"])):
        for v in vals:
            ms = [m for m in MONTHS if mreg(m)[key] == v]
            group(f"{key}: {v}", ms)

    out = Path(args.out)
    out.write_text(json.dumps({"params": vars(args), "months": res_month}, indent=1), encoding="utf-8")
    print(f"\nscritto {out}")


if __name__ == "__main__":
    main()
