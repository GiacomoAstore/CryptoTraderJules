"""
Simulazione a livello di PORTAFOGLIO — configurazione candidata B-60m (EMA 5/13 close 60m, sep 30 bps).

Cosa aggiunge rispetto a eval_p1_candles.py:
  - estrae i singoli trade con timestamp d'ingresso e d'uscita (entry_ts, exit_ts, pnl_bps);
  - simula un CONTO UNICO con capitale iniziale (default 100 EUR) e un limite di posizioni
    aperte contemporaneamente (max_open_positions): quando il limite e' pieno il segnale
    viene SALTATO (non messo in coda);
  - calcola equity finale, drawdown realizzato, trade eseguiti/saltati, quante posizioni
    sarebbero state aperte insieme senza limite.

Uso:
  python scripts/portfolio_sim.py --tf 60 --sep 30 --capital 100 --fee 0.0010 --slip 2
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "signal_engine"))

import eval_story as es  # noqa: E402
import strategy_eval as se  # noqa: E402
from eval_p1_candles import agg_bars, make_strategy  # noqa: E402

D = Decimal


# --------------------------------------------------------------------------- motore con ts
def run_trades_ts(strat, bars: list[dict], symbol: str, fp, fee_rate: D, slippage_bps: D) -> list[dict]:
    """Stesso loop di eval_story.run_strategy_trades, ma registra entry_ts/exit_ts."""
    from collections import deque

    price_hist = deque(maxlen=120)
    tick_hist = deque(maxlen=120)
    trades: list[dict] = []
    position = None
    atr_sl_mult = D("1.8")
    atr_tp_mult = D("3.5")

    def close(pos: dict, px: D, ts: int, reason: str) -> None:
        t = se._close(pos, px, fee_rate, slippage_bps, reason)
        trades.append({"sym": symbol, "entry_ts": pos["entry_ts"], "exit_ts": ts,
                       "pnl_bps": float(t.pnl_bps), "reason": reason,
                       "side": pos["side"], "entry": float(pos["entry"]), "exit": float(t.exit)})

    for bar in bars:
        for tick in se.bar_to_ticks(bar, symbol):
            price_hist.append(tick["price"])
            tick_hist.append(tick)

            snapshot = se.build_snapshot(tick, tick_hist)
            ctx = se.strategy.MarketContext(
                price_history=price_hist, tick_history=tick_hist, current_position=position,
                atr=snapshot.atr, atr_pct=snapshot.atr_pct, spread_bps=snapshot.spread_bps,
            )

            if position:
                sl, tp, px = position["sl"], position["tp"], tick["price"]
                if position["side"] == "BUY":
                    if px <= sl:
                        close(position, sl, tick["timestamp_ms"], "SL")
                        position = None
                    elif px >= tp:
                        close(position, tp, tick["timestamp_ms"], "TP")
                        position = None
                else:
                    if px >= sl:
                        close(position, sl, tick["timestamp_ms"], "SL")
                        position = None
                    elif px <= tp:
                        close(position, tp, tick["timestamp_ms"], "TP")
                        position = None
                continue

            sig = strat.generate_signal(tick, ctx)
            if not sig or position:
                continue
            ok, _ = se.passes_market_filters(snapshot, fp, sig.expected_edge_bps)
            if not ok:
                continue

            atr = snapshot.atr if snapshot.atr > D("0") else tick["price"] * D("0.001")
            slip = tick["price"] * slippage_bps / D("10000")
            if sig.direction == "BUY":
                entry = tick["ask_price"] + slip
                sl = entry - atr * atr_sl_mult
                tp = entry + atr * atr_tp_mult
            else:
                entry = tick["bid_price"] - slip
                sl = entry + atr * atr_sl_mult
                tp = entry - atr * atr_tp_mult
            position = {"side": sig.direction, "entry": entry, "sl": sl, "tp": tp,
                        "entry_ts": tick["timestamp_ms"]}

    if position:
        close(position, bars[-1]["close"], bars[-1]["ts"] + 60000, "EOD")
    return trades


def worker(job: dict) -> dict:
    sym = job["sym"]
    t0 = time.perf_counter()
    fp = es.build_filter_params(se.load_config())
    out: list[dict] = []
    for month in job["months"]:
        bars, _ = es.load_symbol_bars(Path(job["data_dir"]), sym, [month], job.get("max_bars", 0))
        if not bars:
            continue
        bars = agg_bars(bars, job["tf_min"])
        strat = make_strategy(job["sep"], job["tf_min"])
        for t in run_trades_ts(strat, bars, sym, fp, D(job["fee"]), D(job["slip"])):
            t["month"] = month
            out.append(t)
    return {"symbol": sym, "trades": out, "seconds": round(time.perf_counter() - t0, 1)}


# --------------------------------------------------------------------------- portafoglio
def simulate(events: list[dict], capital: float, max_open: int) -> dict:
    """Evento-driven: entra solo se le posizioni aperte sono < max_open. Allocazione = equity/max_open."""
    ev: list[tuple] = []
    for i, t in enumerate(events):
        ev.append((int(t["entry_ts"]), 0, i, t))
        ev.append((int(t["exit_ts"]), 1, i, t))
    # a parita' di ts: prima le uscite (libera lo slot), poi le aperture.
    # kind 0 = ingresso, 1 = uscita: -kind mette davanti l'uscita.
    ev.sort(key=lambda x: (x[0], -x[1], x[3]["sym"]))

    equity = capital
    peak = equity
    max_dd = 0.0
    active: dict[int, dict] = {}
    taken = skipped = 0
    pnl_sum = 0.0

    for ts, kind, idx, t in ev:
        if kind == 1:  # uscita di un trade eseguito
            if idx in active:
                pos = active.pop(idx)
                equity += pos["alloc"] * t["pnl_bps"] / 10000.0
                pnl_sum += pos["alloc"] * t["pnl_bps"] / 10000.0
                if equity > peak:
                    peak = equity
                dd = (peak - equity) / peak * 100.0 if peak > 0 else 0.0
                if dd > max_dd:
                    max_dd = dd
            continue
        # apertura
        if len(active) >= max_open:
            skipped += 1
            continue
        alloc = equity / max_open
        active[idx] = {"alloc": alloc}
        taken += 1

    return {"max_open": max_open, "taken": taken, "skipped": skipped,
            "final_equity": round(equity, 2), "pnl_eur": round(pnl_sum, 2),
            "ret_pct": round((equity / capital - 1.0) * 100.0, 2),
            "max_dd_pct": round(max_dd, 2)}


def max_concurrent(events: list[dict]) -> tuple[int, float]:
    """Posizioni aperte insieme senza limite: massimo e media pesata sul tempo."""
    ev: list[tuple[int, int]] = []
    for t in events:
        ev.append((int(t["entry_ts"]), 1))
        ev.append((int(t["exit_ts"]), -1))  # uscita prima dell'ingresso a parita' di ts
    if not ev:
        return 0, 0.0
    ev.sort(key=lambda x: (x[0], x[1]))
    cur = mx = 0
    area = 0
    t_prev = ev[0][0]
    for ts, d in ev:
        area += cur * (ts - t_prev)
        t_prev = ts
        cur += d
        mx = max(mx, cur)
    span = ev[-1][0] - ev[0][0]
    return mx, (area / span if span > 0 else 0.0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--months", default=",".join(es.DEFAULT_MONTHS))
    ap.add_argument("--tf", default="60", choices=["15", "60"])
    ap.add_argument("--sep", default="30")
    ap.add_argument("--fee", default="0.0010")
    ap.add_argument("--slip", default="2")
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--workers", type=int, default=17)
    ap.add_argument("--limit", default="1,2,3,5,17")
    ap.add_argument("--out", default=str(ROOT / "reports" / "portfolio_sim.json"))
    args = ap.parse_args()

    tf_min = int(args.tf)
    months = [m.strip() for m in args.months.split(",") if m.strip()]
    syms = sorted(p.name for p in Path(args.data_dir).iterdir() if p.is_dir())
    limits = [int(x) for x in args.limit.split(",")]

    print(f"=== portfolio_sim B-{tf_min}m sep {args.sep}  capitale {args.capital} EUR  coppie {len(syms)} ===", flush=True)
    t0 = time.perf_counter()
    events: list[dict] = []
    with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(syms)))) as ex:
        futs = {ex.submit(worker, {"sym": s, "data_dir": args.data_dir, "months": months,
                                   "tf_min": tf_min, "sep": args.sep, "fee": args.fee,
                                   "slip": args.slip}): s for s in syms}
        for fut in as_completed(futs):
            r = fut.result()
            events.extend(r["trades"])
            print(f"[{r['symbol']}] {len(r['trades'])} trade ({r['seconds']}s)", flush=True)

    events.sort(key=lambda t: (t["entry_ts"], t["sym"]))
    mx, avg = max_concurrent(events)
    print(f"\ntotale trade {len(events)}  —  posizioni simultanee: max {mx}, media {avg:.2f}")
    print(f"\n{'limite':>6} {'eseguiti':>9} {'saltati':>8} {'equity fine':>12} {'ritorno%':>9} {'maxDD%':>8}")
    print("-" * 60)
    results = []
    for lim in limits:
        r = simulate(events, args.capital, lim)
        results.append(r)
        print(f"{lim:>6} {r['taken']:>9} {r['skipped']:>8} {r['final_equity']:>12.2f} "
              f"{r['ret_pct']:>9.2f} {r['max_dd_pct']:>8.2f}")

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"params": vars(args), "n_trades": len(events),
                               "max_concurrent": mx, "avg_concurrent": avg,
                               "events": events, "results": results}, indent=1), encoding="utf-8")
    print(f"\ntempo {round(time.perf_counter() - t0, 1)}s  scritto {out}")


if __name__ == "__main__":
    main()
