"""
Test punto 1 — turnover ridotto: alzare la soglia di separazione delle EMA (bps) e/o
passare a un timeframe più lungo (barre 1m aggregate a 15m), coi costi OKX.

  python scripts/eval_p1.py --sep 15,30 --timeframe 1m
  python scripts/eval_p1.py --sep 5,15,30 --timeframe 15m
  python scripts/eval_p1.py --sep 15 --symbols BTCUSDT --workers 1 --max-bars 20000

Costa: fee 0,0010 per lato = taker spot OKX Europe (0,10%); slippage 2 bps per lato.
Solo la variante B di EMACrossoverStrategy (fast 5 / slow 13): le altre strategie e la
variante A restano fuori, altrimenti il confronto con il test base si sporca.

Non modifica il config del bot: i parametri si sostituiscono in memoria. Il gate dei
filtri resta al tasso del config (0,001 = 0,10%), che coincide col taker OKX.
Ripresa: il file --out fa da checkpoint, come eval_story.
"""
from __future__ import annotations

import argparse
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

import strategy  # noqa: E402
import eval_story as es  # noqa: E402
import strategy_eval as se  # noqa: E402

D = Decimal


def agg_bars(bars: list[dict], minutes: int) -> list[dict]:
    """Aggrega candele 1m in candele di <minutes> minuti (open primo, close ultimo)."""
    if minutes <= 1:
        return bars
    out = []
    for i in range(0, len(bars), minutes):
        chunk = bars[i:i + minutes]
        out.append({
            "open": chunk[0]["open"],
            "high": max(b["high"] for b in chunk),
            "low": min(b["low"] for b in chunk),
            "close": chunk[-1]["close"],
            "volume": sum(b["volume"] for b in chunk),
            "ts": chunk[0]["ts"],
        })
    return out


def make_strategy(sep: str) -> object:
    """Variante B di EMACrossoverStrategy con soglia di separazione <sep> bps."""
    return strategy.EMACrossoverStrategy({
        "fast_period": 5, "slow_period": 13, "min_separation_bps": sep,
        "max_spread_bps": 8, "min_book_qty": 0.02, "weight": 1.2, "ab_variant": "B",
    })


def worker(job: dict) -> dict:
    sym = job["sym"]
    t0 = time.perf_counter()
    cfg = se.load_config()
    fp = es.build_filter_params(cfg)
    bars, used = es.load_symbol_bars(Path(job["data_dir"]), sym, job["months"], job["max_bars"])
    if not bars:
        return {"symbol": sym, "bars": 0, "files": used, "seconds": 0.0, "results": []}
    bars = agg_bars(bars, job["tf_min"])

    out = []
    for sep in job["seps"]:
        strat = make_strategy(sep)
        trades = es.run_strategy_trades(strat, bars, sym, fp, D(job["fee"]), D(job["slip"]))
        m = se._metrics(trades, strat.name)
        m.setdefault("sharpe", 0.0)
        m["key"] = f"EMA_B_{job['tf']}_sep{sep}"
        m["variant"] = "B"
        m["wins"] = sum(1 for t in trades if t.pnl_bps > 0)
        m["gross_win"] = float(sum(t.pnl_bps for t in trades if t.pnl_bps > 0)) if trades else 0.0
        m["gross_loss"] = float(abs(sum(t.pnl_bps for t in trades if t.pnl_bps <= 0))) if trades else 0.0
        out.append(m)
    return {"symbol": sym, "bars": len(bars), "files": used,
            "seconds": round(time.perf_counter() - t0, 1), "results": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--symbols", default="all")
    ap.add_argument("--months", default=",".join(es.DEFAULT_MONTHS))
    ap.add_argument("--sep", default="15,30", help="soglie di separazione in bps, separate da virgola")
    ap.add_argument("--timeframe", default="1m", choices=["1m", "15m"])
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--fee", default="0.0010", help="commissione per lato (0.0010 = taker OKX Europe)")
    ap.add_argument("--slip", default="2", help="slippage in bps per lato")
    ap.add_argument("--max-bars", type=int, default=0)
    ap.add_argument("--out", default=str(ROOT / "reports" / "eval_p1_results.json"))
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()

    tf_min = 15 if args.timeframe == "15m" else 1
    seps = [s.strip() for s in args.sep.split(",") if s.strip()]
    data_dir = Path(args.data_dir)
    months = [m.strip() for m in args.months.split(",") if m.strip()]
    if args.symbols == "all":
        syms = sorted(p.name for p in data_dir.iterdir() if p.is_dir())
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_tag = f"{args.timeframe}|{args.fee}|{args.slip}|{','.join(seps)}"
    state: dict = {"params": {"months": months, "timeframe": args.timeframe, "seps": seps,
                              "fee": args.fee, "slip": args.slip}, "runs": {}}
    if out_path.exists() and not args.fresh:
        try:
            state = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    done = state.setdefault("runs", {}).setdefault(cfg_tag, {})
    todo = [s for s in syms if s not in done]

    print(f"=== eval_p1  tf={args.timeframe}  sep={seps}  fee={args.fee}/lato  slip={args.slip}bps  "
          f"coppie={len(syms)}  da fare={len(todo)} ===", flush=True)

    def save() -> None:
        out_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    if todo:
        t0 = time.perf_counter()
        with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(todo)))) as ex:
            futs = {ex.submit(worker, {"sym": s, "data_dir": str(data_dir), "months": months,
                                       "seps": seps, "tf": args.timeframe, "tf_min": tf_min,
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
                save()
                print(f"[{sym}] {r['bars']} barre {args.timeframe}, {r['seconds']}s", flush=True)
                for m in r["results"]:
                    es.print_row(f"  {m['key']}", m)
        print(f"\ntempo: {round(time.perf_counter() - t0, 1)}s", flush=True)

    print(f"\n=== AGGREGATO tf={args.timeframe} sep={seps} fee={args.fee} ===")
    print(es.HEAD)
    print("-" * 80)
    agg = es.aggregate(done)
    for m in agg:
        es.print_row(m["name"], m)
    state["runs"][cfg_tag] = done
    state.setdefault("aggregate", {})[cfg_tag] = agg
    save()
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
