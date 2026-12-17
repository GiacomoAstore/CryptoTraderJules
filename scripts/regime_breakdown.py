"""
Rottura per mese e per regime — configurazione candidata EMA 5/13 su close 60m, sep 30 bps.

Legge i results per mese gia' prodotti da eval_p1_candles (reports/eval_p1_month_<M>.json)
e, per ciascuna coppia-mese, misura il regime dalle candele 60m:
  ret_pct  = rendimento del mese (close fine / open inizio - 1)
  er       = efficienza di Kaufman: |C_n - C_0| / somma|C_i - C_{i-1}|  (0 = ruggine, 1 = trend puro)
  vol_h    = deviazione standard dei rendimenti orari (in %)
  rng_pct  = (max - min) / open  (ampiezza del mese)

Classi (a priori):
  trend_up   : ret >= +5% e er >= 0.15
  trend_down : ret <= -5% e er >= 0.15
  range      : altrimenti

Uso:  python scripts/regime_breakdown.py [--tf 60 --sep 30]
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import eval_story as es  # noqa: E402
from eval_p1_candles import agg_bars  # noqa: E402

MONTHS = ["2025-09", "2026-02", "2026-08", "2026-11"]


def regime_stats(bars60: list[dict]) -> dict:
    closes = [float(b["close"]) for b in bars60]
    c0, cn = closes[0], closes[-1]
    ret = (cn / c0 - 1.0) * 100.0
    path = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes)))
    er = abs(cn - c0) / path if path > 0 else 0.0
    rets = [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes)) if closes[i - 1]]
    vol = statistics.pstdev(rets) * 100.0 if len(rets) > 1 else 0.0
    hi = max(float(b["high"]) for b in bars60)
    lo = min(float(b["low"]) for b in bars60)
    return {"ret_pct": ret, "er": er, "vol_h": vol, "rng_pct": (hi - lo) / c0 * 100.0}


def classify(s: dict) -> str:
    """Classe di direzione dal rendimento del mese (soglia +-5%)."""
    if s["ret_pct"] >= 5.0:
        return "rialzo"
    if s["ret_pct"] <= -5.0:
        return "ribasso"
    return "laterale"


def vol_class(vol: float, med: float) -> str:
    return "vol_alta" if vol >= med else "vol_bassa"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="60")
    ap.add_argument("--sep", default="30")
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--months", default=",".join(MONTHS))
    ap.add_argument("--out", default="")
    args = ap.parse_args()
    tf_min = int(args.tf)
    MONTHS[:] = [m.strip() for m in args.months.split(",") if m.strip()]
    data_dir = Path(args.data_dir)
    syms = sorted(p.name for p in data_dir.iterdir() if p.is_dir())

    rows = []
    for m in MONTHS:
        rep = ROOT / "reports" / f"eval_p1_month_{m}.json"
        if not rep.exists():
            print(f"manca {rep.name} — salto il mese {m}")
            continue
        state = json.loads(rep.read_text(encoding="utf-8"))
        runs = state.get("runs", {})
        if not runs:
            continue
        done = list(runs.values())[0]
        for sym in syms:
            if sym not in done:
                continue
            res = [r for r in done[sym].get("results", []) if r["key"].endswith(f"sep{args.sep}")]
            if not res:
                continue
            r0 = res[0]
            bars, _ = es.load_symbol_bars(data_dir, sym, [m], 0)
            if not bars:
                continue
            st = regime_stats(agg_bars(bars, tf_min))
            st["month"] = m
            st["symbol"] = sym
            st["cls"] = classify(st)
            st["trades"] = r0["trades"]
            st["exp"] = r0["expectancy_bps"]
            st["win"] = r0["win_rate"]
            rows.append(st)

    # dettaglio per mese
    print(f"\n=== Dettaglio per mese — EMA 5/13 close {tf_min}m sep {args.sep} bps ===")
    for m in MONTHS:
        ms = [r for r in rows if r["month"] == m]
        if not ms:
            continue
        tr = sum(r["trades"] for r in ms)
        exp = sum(r["trades"] * r["exp"] for r in ms) / tr if tr else 0.0
        win = sum(r["trades"] * r["win"] for r in ms) / tr if tr else 0.0
        btc = next((r for r in ms if r["symbol"] == "BTCUSDT"), None)
        btc_txt = (f"BTC {btc['ret_pct']:+.1f}% er={btc['er']:.2f} vol={btc['vol_h']:.2f}%"
                   if btc else "")
        print(f"{m}: trade {tr:>3}  E {exp:+7.2f}  win {win:5.1f}%  | {btc_txt}")

    # regime del mese preso da BTC (direzione, volatilita', efficienza)
    btc_by_m = {}
    for m in MONTHS:
        b = next((r for r in rows if r["month"] == m and r["symbol"] == "BTCUSDT"), None)
        if b:
            btc_by_m[m] = b
    vols = sorted(b["vol_h"] for b in btc_by_m.values())
    vol_med = statistics.median(vols) if vols else 0.0

    def month_regime(m: str) -> dict:
        b = btc_by_m.get(m)
        if not b:
            return {"dir": "n/d", "vol": "n/d", "eff": "n/d"}
        return {"dir": classify(b), "vol": vol_class(b["vol_h"], vol_med),
                "eff": "efficiente" if b["er"] >= 0.10 else "rumoroso"}

    print("\n=== Regime del mese (riferimento BTC) e risultato ===")
    print(f"{'Mese':<9} {'dir':<9} {'vol':<9} {'eff':<11} {'trade':>6} {'E[bps]':>8} {'win%':>6}")
    print("-" * 64)
    for m in MONTHS:
        ms = [r for r in rows if r["month"] == m]
        if not ms:
            continue
        tr = sum(r["trades"] for r in ms)
        exp = sum(r["trades"] * r["exp"] for r in ms) / tr if tr else 0.0
        win = sum(r["trades"] * r["win"] for r in ms) / tr if tr else 0.0
        rg = month_regime(m)
        print(f"{m:<9} {rg['dir']:<9} {rg['vol']:<9} {rg['eff']:<11} "
              f"{tr:>6} {exp:>8.2f} {win:>6.1f}")

    def group(name: str, months: list[str]) -> None:
        cs = [r for r in rows if r["month"] in months]
        tr = sum(r["trades"] for r in cs)
        if tr == 0:
            print(f"{name:<22} {'':>22} 0 trade")
            return
        exp = sum(r["trades"] * r["exp"] for r in cs) / tr
        win = sum(r["trades"] * r["win"] for r in cs) / tr
        print(f"{name:<22} {','.join(months):<22} trade {tr:>3}  E {exp:+7.2f}  win {win:5.1f}%")

    print("\n=== Aggregato per regime ===")
    group("direzione: rialzo", [m for m in MONTHS if month_regime(m)["dir"] == "rialzo"])
    group("direzione: ribasso", [m for m in MONTHS if month_regime(m)["dir"] == "ribasso"])
    group("direzione: laterale", [m for m in MONTHS if month_regime(m)["dir"] == "laterale"])
    group("vol: bassa", [m for m in MONTHS if month_regime(m)["vol"] == "vol_bassa"])
    group("vol: alta", [m for m in MONTHS if month_regime(m)["vol"] == "vol_alta"])
    group("efficienza: trend", [m for m in MONTHS if month_regime(m)["eff"] == "efficiente"])
    group("efficienza: rumoroso", [m for m in MONTHS if month_regime(m)["eff"] == "rumoroso"])

    out = Path(args.out) if args.out else ROOT / "reports" / f"regime_breakdown_{tf_min}m_sep{args.sep}.json"
    out.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    print(f"\nscritto {out}")


if __name__ == "__main__":
    main()
