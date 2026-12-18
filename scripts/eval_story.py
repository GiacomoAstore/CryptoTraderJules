"""
Backtest storico locale su candele 1m (zip Binance Vision) — parallelo a strategy_eval.py.

Non modifica strategy_eval.py: importa il motore di simulazione (build_strategies,
build_snapshot, passes_market_filters, bar_to_ticks, _close, _metrics) e riusa lo
stesso formato di tabella. Un solo blocco e' duplicato: FilterParams, costruito qui
dal config per non toccare l'originale.

  python scripts/eval_story.py                                   # 17 coppie, 4 mesi, 8 processi
  python scripts/eval_story.py --symbols BTCUSDT --workers 1    # una coppia
  python scripts/eval_story.py --months 2026-11 --max-bars 2000 # prova rapida
  python scripts/eval_story.py --fresh                          # ignora la ripresa

Dati attesi: <data-dir>/<COPPIA>/<COPPIA>-1m-<MESE>.zip  (formato Binance Vision,
senza intestazione: open_time, open, high, low, close, volume, close_time, ...).

Ripresa: il file --out (default reports/eval_story_results.json) fa da checkpoint;
al riavvio le coppie gia' presenti vengono saltate.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
import time
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "signal_engine"))

import strategy_eval as se  # noqa: E402
from market_filters import FilterParams  # noqa: E402

D = Decimal
DEFAULT_MONTHS = ["2025-09", "2026-02", "2026-08", "2026-11"]


# --------------------------------------------------------------------------- dati
def load_zip_bars(path: Path, max_bars: int | None = None) -> list[dict]:
    """Candele 1m da uno zip Binance Vision (nessuna intestazione)."""
    bars: list[dict] = []
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            for i, row in enumerate(csv.reader(io.TextIOWrapper(fh, encoding="utf-8"))):
                if max_bars and i >= max_bars:
                    break
                bars.append({
                    "open": D(row[1]), "high": D(row[2]), "low": D(row[3]),
                    "close": D(row[4]), "volume": D(row[5]), "ts": int(row[0]),
                })
    return bars


def load_symbol_bars(data_dir: Path, sym: str, months: list[str],
                     max_bars: int | None = None) -> tuple[list[dict], int]:
    """Concatena i mesi di una coppia in ordine cronologico. Ritorna (barre, file usati)."""
    bars: list[dict] = []
    used = 0
    for m in sorted(months):
        p = data_dir / sym / f"{sym}-1m-{m}.zip"
        if not p.exists():
            print(f"[{sym}] manca {p.name}", flush=True)
            continue
        bars.extend(load_zip_bars(p, max_bars))
        used += 1
        if max_bars and len(bars) >= max_bars:
            break
    bars.sort(key=lambda b: b["ts"])
    return bars, used


# --------------------------------------------------------------------------- motore
def build_filter_params(cfg: dict) -> FilterParams:
    """Copia del blocco dentro main() di strategy_eval.py (tenuto separato per non toccarlo)."""
    sf = cfg.get("signal_filters", {})
    return FilterParams(
        max_spread_bps=D(str(sf.get("max_spread_bps", 10))),
        min_atr_pct=D(str(sf.get("min_atr_pct", "0.0006"))),
        max_atr_pct=D(str(sf.get("max_atr_pct", "0.025"))),
        min_volume_window=D(str(sf.get("min_volume_window", 0))),
        volume_window_ms=int(sf.get("volume_window_ms", 3000)),
        max_chop_ratio=D(str(sf.get("max_chop_ratio", 5.5))),
        commission_rate=D(str(sf.get("commission_rate", "0.001"))),
        min_edge_vs_fees_mult=D(str(sf.get("min_edge_vs_fees_mult", "2.5"))),
        min_expected_move_bps=D(str(sf.get("min_expected_move_bps", 12))),
    )


def run_strategy_trades(strat, bars: list[dict], symbol: str, filter_params: FilterParams,
                        fee_rate: D, slippage_bps: D) -> list:
    """Copia di simulate_strategy() che restituisce le operazioni invece delle sole metriche.
    Se cambia il loop in strategy_eval.simulate_strategy va riallineato."""
    from collections import deque

    price_hist = deque(maxlen=120)
    tick_hist = deque(maxlen=120)
    trades = []
    position = None
    atr_sl_mult = D("1.8")
    atr_tp_mult = D("3.5")

    for bar in bars:
        for tick in se.bar_to_ticks(bar, symbol):
            price_hist.append(tick["price"])
            tick_hist.append(tick)

            snapshot = se.build_snapshot(tick, tick_hist)
            ctx = se.strategy.MarketContext(
                price_history=price_hist,
                tick_history=tick_hist,
                current_position=position,
                atr=snapshot.atr,
                atr_pct=snapshot.atr_pct,
                spread_bps=snapshot.spread_bps,
            )

            if position:
                sl = position["sl"]
                tp = position["tp"]
                px = tick["price"]
                if position["side"] == "BUY":
                    if px <= sl:
                        trades.append(se._close(position, sl, fee_rate, slippage_bps, "SL"))
                        position = None
                    elif px >= tp:
                        trades.append(se._close(position, tp, fee_rate, slippage_bps, "TP"))
                        position = None
                else:
                    if px >= sl:
                        trades.append(se._close(position, sl, fee_rate, slippage_bps, "SL"))
                        position = None
                    elif px <= tp:
                        trades.append(se._close(position, tp, fee_rate, slippage_bps, "TP"))
                        position = None
                continue

            sig = strat.generate_signal(tick, ctx)
            if not sig or position:
                continue
            ok, _ = se.passes_market_filters(snapshot, filter_params, sig.expected_edge_bps)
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

            position = {"side": sig.direction, "entry": entry, "sl": sl, "tp": tp}

    if position:
        trades.append(se._close(position, bars[-1]["close"], fee_rate, slippage_bps, "EOD"))

    return trades


# --------------------------------------------------------------------------- worker
def _worker(job: dict) -> dict:
    sym = job["sym"]
    t0 = time.perf_counter()
    cfg = se.load_config()
    fp = build_filter_params(cfg)
    bars, used = load_symbol_bars(Path(job["data_dir"]), sym, job["months"], job["max_bars"])
    if not bars:
        return {"symbol": sym, "bars": 0, "files": used, "seconds": 0.0, "results": []}

    out = []
    for i, strat in enumerate(se.build_strategies(cfg)):
        trades = run_strategy_trades(strat, bars, sym, fp, D(job["fee"]), D(job["slip"]))
        m = se._metrics(trades, strat.name)
        m.setdefault("sharpe", 0.0)
        m["key"] = f"{strat.name}#{i}"
        m["variant"] = getattr(strat, "ab_variant", None) or (strat.params.get("ab_variant") if hasattr(strat, "params") else None)
        m["gross_win"] = float(sum(t.pnl_bps for t in trades if t.pnl_bps > 0)) if trades else 0.0
        m["gross_loss"] = float(abs(sum(t.pnl_bps for t in trades if t.pnl_bps <= 0))) if trades else 0.0
        m["wins"] = sum(1 for t in trades if t.pnl_bps > 0)
        out.append(m)

    return {"symbol": sym, "bars": len(bars), "files": used,
            "seconds": round(time.perf_counter() - t0, 1), "results": out}


# --------------------------------------------------------------------------- stampa
HEAD = f"{'Strategy':<28} {'Trades':>6} {'E[bps]':>8} {'Win%':>7} {'PF':>6} {'Sharpe':>7} {'MaxDD':>8}"


def print_row(label: str, m: dict) -> None:
    print(f"{label:<28} {m['trades']:>6} {m['expectancy_bps']:>8.2f} {m['win_rate']:>6.1f} "
          f"{m['profit_factor']:>6.2f} {m.get('sharpe', 0.0):>7.2f} {m['max_dd_bps']:>8.1f}", flush=True)


def aggregate(symbols_data: dict) -> list[dict]:
    keys: list[str] = []
    names: dict[str, str] = {}
    for d in symbols_data.values():
        for m in d["results"]:
            if m["key"] not in keys:
                keys.append(m["key"])
                names[m["key"]] = f"{m['name']} {m.get('variant') or ''}".strip()
    agg = []
    for k in keys:
        n = wins = 0
        gw = gl = 0.0
        dd = 0.0
        sum_pnl = 0.0
        for d in symbols_data.values():
            for m in d["results"]:
                if m["key"] != k:
                    continue
                n += m["trades"]
                wins += m.get("wins", 0)
                gw += m.get("gross_win", 0.0)
                gl += m.get("gross_loss", 0.0)
                sum_pnl += m["expectancy_bps"] * m["trades"]
                dd = max(dd, m["max_dd_bps"])
        if n == 0:
            agg.append({"key": k, "name": names[k], "trades": 0, "expectancy_bps": 0.0,
                        "win_rate": 0.0, "profit_factor": 0.0, "sharpe": 0.0, "max_dd_bps": 0.0})
            continue
        mean = sum_pnl / n
        agg.append({
            "key": k, "name": names[k], "trades": n,
            "expectancy_bps": mean, "win_rate": wins / n * 100,
            "profit_factor": (gw / gl) if gl > 0 else 999.0,
            "sharpe": 0.0, "max_dd_bps": dd,
        })
    return agg


# --------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--symbols", default="all", help="'all' oppure elenco separato da virgole")
    ap.add_argument("--months", default=",".join(DEFAULT_MONTHS))
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--fee", default="0.0010", help="commissione per lato (0.0010 = taker spot OKX Europe; Crypto.com 0.0012)")
    ap.add_argument("--slip", default="2", help="slippage in bps per lato")
    ap.add_argument("--max-bars", type=int, default=0)
    ap.add_argument("--out", default=str(ROOT / "reports" / "eval_story_results.json"))
    ap.add_argument("--fresh", action="store_true", help="ignora il checkpoint")
    args = ap.parse_args()

    data_dir = Path(args.data_dir)
    months = [m.strip() for m in args.months.split(",") if m.strip()]
    if args.symbols == "all":
        syms = sorted(p.name for p in data_dir.iterdir() if p.is_dir())
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    state: dict = {"params": {"months": months, "fee": args.fee, "slip": args.slip,
                              "max_bars": args.max_bars}, "symbols": {}}
    if out_path.exists() and not args.fresh:
        try:
            caricato = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            caricato = None
        if caricato is not None:
            if caricato.get("params") == state["params"]:
                state = caricato
            else:
                print("checkpoint con parametri diversi: riparto da capo "
                      f"(salvati {caricato.get('params')})", flush=True)
    done = state.get("symbols", {})

    todo = [s for s in syms if s not in done]
    print(f"=== eval_story  coppie={len(syms)}  da fare={len(todo)}  mesi={','.join(months)}  "
          f"fee={args.fee}  slip={args.slip}bps  workers={args.workers} ===\n", flush=True)

    def save() -> None:
        out_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    if todo:
        t0 = time.perf_counter()
        with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(todo)))) as ex:
            futs = {ex.submit(_worker, {"sym": s, "data_dir": str(data_dir), "months": months,
                                        "fee": args.fee, "slip": args.slip,
                                        "max_bars": args.max_bars}): s for s in todo}
            for fut in as_completed(futs):
                sym = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:  # noqa: BLE001
                    print(f"[{sym}] ERRORE: {e!r}", flush=True)
                    continue
                done[sym] = r
                state["symbols"] = done
                save()
                print(f"[{sym}] {r['bars']} barre, {r['files']} file, {r['seconds']}s", flush=True)
                for m in r["results"]:
                    print_row(f"  {m['name']} {m.get('variant') or ''}", m)
        print(f"\ntempo: {round(time.perf_counter() - t0, 1)}s", flush=True)

    print("\n=== AGGREGATO (tutte le coppie) ===")
    print(HEAD)
    print("-" * 80)
    for m in aggregate(done):
        print_row(m["name"], m)

    state["aggregate"] = aggregate(done)
    state["completed"] = sorted(done)
    save()
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
