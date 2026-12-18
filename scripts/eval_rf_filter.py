"""
Test del filtro Random Forest per regime — B-60m sep30, con e senza filtro.

  python scripts/eval_rf_filter.py --split train --workers 17
  python scripts/eval_rf_filter.py --split validation --workers 17

split train      : primo set (4 mesi, un mese per regime).  E' il test con
                   addestramento: il modello di ogni mese e' quello addestrato
                   sul mese stesso.
split validation : secondo set (4 mesi, un mese per regime).  SOLA INFERENZA:
                   stessi modelli, mai entrati in contatto con questi mesi.

Per ogni coppia e mese gira la stessa strategia di eval_p1_candles:
EMACandleStrategy B (EMA 5/13 su close di candele 60m, soglia 30 bps), SL 1.8 ATR,
TP 3.5 ATR, chiusura a fine mese (EOD), fee 0,10% per lato, slippage 2 bps.
Con il filtro: il BUY viene scartato se il modello del regime da'
P(rialzo prossima ora) < --threshold (default 0.5); i SELL passano sempre.

Le feature del filtro sono calcolate sui close veri delle candele orarie
(bar_closes), non sull'ultimo tick sintetico.
Uscita: reports/eval_rf_filter.json (checkpoint per coppia, --fresh per azzerare).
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

import strategy_eval as se  # noqa: E402
import eval_story as es  # noqa: E402
import eval_p1_candles as ec  # noqa: E402
from ml_filter import (  # noqa: E402
    MLFilteredStrategy,
    ModelStore,
    RandomForestPredictor,
    TRAIN_MONTHS,
    VALIDATION_MONTHS,
    regime_for_train_month,
    regime_for_validation_month,
)

D = Decimal


def _pack(trades) -> dict:
    m = se._metrics(trades, "B-60m")
    gross_win = float(sum(t.pnl_bps for t in trades if t.pnl_bps > 0)) if trades else 0.0
    gross_loss = float(abs(sum(t.pnl_bps for t in trades if t.pnl_bps <= 0))) if trades else 0.0
    return {
        "trades": m["trades"],
        "wins": sum(1 for t in trades if t.pnl_bps > 0),
        "expectancy_bps": round(float(m["expectancy_bps"]), 2),
        "win_rate": round(float(m["win_rate"]), 1),
        "profit_factor": round(float(m["profit_factor"]), 2),
        "sharpe": round(float(m.get("sharpe", 0.0)), 2),
        "sum_pnl_bps": round(float(sum(float(t.pnl_bps) for t in trades)), 1),
        "gross_win": round(gross_win, 1),
        "gross_loss": round(gross_loss, 1),
    }


def _worker(job: dict) -> dict:
    sym = job["sym"]
    t0 = time.perf_counter()
    cfg = se.load_config()
    fp = es.build_filter_params(cfg)
    fee, slip = D(job["fee"]), D(job["slip"])
    bars, used = es.load_symbol_bars(Path(job["data_dir"]), sym, [job["month"]], None)
    if not bars:
        return {"symbol": sym, "bars": 0, "files": used, "seconds": 0.0}
    bars = ec.agg_bars(bars, job["tf_min"])
    closes = [float(b["close"]) for b in bars]

    baseline = ec.make_strategy(job["sep"], job["tf_min"])
    trades_base = es.run_strategy_trades(baseline, bars, sym, fp, fee, slip)

    predictor = RandomForestPredictor(ModelStore(job["models_dir"]))
    inner = ec.make_strategy(job["sep"], job["tf_min"])
    filtered = MLFilteredStrategy(
        inner,
        predictor=predictor,
        regime=job["regime"],
        threshold=job["threshold"],
        timeframe_minutes=job["tf_min"],
        bar_closes=closes,
    )
    trades_filt = es.run_strategy_trades(filtered, bars, sym, fp, fee, slip)

    return {
        "symbol": sym,
        "bars": len(bars),
        "files": used,
        "seconds": round(time.perf_counter() - t0, 1),
        "baseline": _pack(trades_base),
        "filtered": _pack(trades_filt),
        "filter": dict(filtered.stats),
    }


def _aggregate(per_symbol: dict[str, dict]) -> dict:
    out: dict = {}
    for k in ("baseline", "filtered"):
        tr = sum(r[k]["trades"] for r in per_symbol.values() if k in r)
        wins = sum(r[k]["wins"] for r in per_symbol.values() if k in r)
        pnl = sum(r[k]["sum_pnl_bps"] for r in per_symbol.values() if k in r)
        gw = sum(r[k]["gross_win"] for r in per_symbol.values() if k in r)
        gl = sum(r[k]["gross_loss"] for r in per_symbol.values() if k in r)
        out[k] = {
            "trades": tr,
            "expectancy_bps": round(pnl / tr, 2) if tr else 0.0,
            "win_rate": round(wins / tr * 100, 1) if tr else 0.0,
            "profit_factor": round(gw / gl, 2) if gl > 0 else 999.0,
            "sum_pnl_bps": round(pnl, 1),
        }
    sig = {"signals": 0, "buy": 0, "vetoed": 0, "abstain": 0}
    for r in per_symbol.values():
        for key in sig:
            sig[key] += int(r.get("filter", {}).get(key, 0))
    out["signals"] = sig
    sig_check = {}
    for k in ("baseline", "filtered"):
        sig_check[k] = {"trades": out[k]["trades"], "expectancy_bps": out[k]["expectancy_bps"]}
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="train", choices=["train", "validation"])
    ap.add_argument("--months", default="", help="filtro sui mesi dello split scelto")
    ap.add_argument("--symbols", default="all", help="'all' oppure elenco separato da virgole")
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--tf", default="60")
    ap.add_argument("--sep", default="30")
    ap.add_argument("--fee", default="0.0010")
    ap.add_argument("--slip", default="2")
    ap.add_argument("--threshold", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default=str(ROOT / "reports" / "eval_rf_filter.json"))
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()

    tf_min = int(args.tf)
    data_dir = Path(args.data_dir)
    resolver = regime_for_train_month if args.split == "train" else regime_for_validation_month

    if args.months:
        months = []
        for m in args.months.split(","):
            m = m.strip()
            if m:
                resolver(m)  # rifiuta i mesi dell'altro split
                months.append(m)
    else:
        months = sorted(TRAIN_MONTHS if args.split == "train" else VALIDATION_MONTHS)

    if args.symbols == "all":
        syms = sorted(p.name for p in data_dir.iterdir() if p.is_dir())
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    state: dict = {"params": {"split": args.split, "months": months, "timeframe_min": tf_min,
                              "sep": args.sep, "fee": args.fee, "slip": args.slip,
                              "threshold": args.threshold,
                              "models_dir": str(args.models_dir)}, "splits": {}}
    if out_path.exists() and not args.fresh:
        try:
            caricato = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            caricato = None
        if caricato is not None:
            if caricato.get("params") == state["params"]:
                state = caricato
            else:
                print("checkpoint con parametri diversi: riparto da capo "
                      f"(salvati {caricato.get('params')})", flush=True)
    split_state = state.setdefault("splits", {}).setdefault(args.split, {"months": {}})
    split_state.setdefault("months", {})

    print(f"=== eval_rf_filter  split={args.split}  mesi={months}  tf={tf_min}m sep={args.sep}  "
          f"fee={args.fee}/lato slip={args.slip}  soglia={args.threshold}  coppie={len(syms)} ===", flush=True)

    def save() -> None:
        out_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    for month in months:
        reg = resolver(month)
        mstate = split_state["months"].setdefault(month, {"regime": reg.key, "per_symbol": {}})
        per = mstate.setdefault("per_symbol", {})
        todo = [s for s in syms if s not in per]
        if todo:
            t0 = time.perf_counter()
            with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(todo)))) as ex:
                futs = {
                    ex.submit(_worker, {
                        "sym": s, "month": month, "regime": reg.key, "data_dir": str(data_dir),
                        "models_dir": args.models_dir, "tf_min": tf_min, "sep": args.sep,
                        "fee": args.fee, "slip": args.slip, "threshold": args.threshold,
                    }): s for s in todo
                }
                for fut in as_completed(futs):
                    sym = futs[fut]
                    try:
                        r = fut.result()
                    except Exception as e:  # noqa: BLE001
                        print(f"[{month} {sym}] ERRORE: {e!r}", flush=True)
                        continue
                    per[sym] = r
                    save()
            print(f"[{month}] {reg.key}: {len(todo)} coppie in {round(time.perf_counter() - t0, 1)}s", flush=True)
        agg = _aggregate(per)
        mstate["aggregate"] = agg
        save()
        b, f, s = agg["baseline"], agg["filtered"], agg["signals"]
        print(f"  {month} {reg.key:<18} base {b['trades']:>4} tr  E {b['expectancy_bps']:>7.2f}  |  "
              f"filtro {f['trades']:>4} tr  E {f['expectancy_bps']:>7.2f}  (vetati {s['vetoed']}/{s['buy']})",
              flush=True)

    # aggregato dello split
    all_per: dict[str, dict] = {}
    for month, mstate in split_state["months"].items():
        for sym, r in mstate.get("per_symbol", {}).items():
            all_per[f"{month}:{sym}"] = r
    split_state["aggregate"] = _aggregate(all_per)
    save()
    a = split_state["aggregate"]
    print(f"\n=== AGGREGATO {args.split} ===")
    for k in ("baseline", "filtered"):
        x = a[k]
        print(f"  {k:<9} trade {x['trades']:>4}  E {x['expectancy_bps']:>7.2f}  win {x['win_rate']:>5.1f}%  "
              f"PF {x['profit_factor']:>5.2f}  somma {x['sum_pnl_bps']:>8.1f} bps")
    print(f"  segnali: BUY {a['signals']['buy']}  vetati {a['signals']['vetoed']}  "
          f"astensione {a['signals']['abstain']}  (su {a['signals']['signals']} segnali)")
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
