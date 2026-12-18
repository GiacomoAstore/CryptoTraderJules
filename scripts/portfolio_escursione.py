"""
Portafoglio del filtro escursione (Random Forest sul bias) — N posizioni parallele.

  python scripts/portfolio_escursione.py --caso caso2 --split train --limits 1,2,20 --capital 100 --workers 12
  python scripts/portfolio_escursione.py --caso caso2 --split validation

Stessa strategia e costi di eval_rf_escursione.py (EMA 5/13 candele 60m, soglia 30 bps,
SL 1.8 ATR, TP 3.5 ATR, EOD, fee 0,10% per lato, slippage 2 bps).  Per ogni coppia-mese
estrae gli eventi (entry_ts, exit_ts, pnl_bps) dei trade con e senza filtro
(portfolio_sim.run_trades_ts), li mette in un checkpoint e poi simula UN CONTO UNICO:
capitale --capital, posizioni aperte al massimo --limits con allocazione = equity / limite
(portfolio_sim.simulate).  Quando il limite e' pieno il segnale viene saltato, non messo
in coda.

Uscita: reports/portfolio_escursione.json (eventi per coppia, simulazioni per split e limite).
Riprende dal checkpoint: rilanciare lo stesso comando dopo un'interruzione non rifa' il fatto.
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
import portfolio_sim as ps  # noqa: E402
from ml_filter import (  # noqa: E402
    ModelStore,
    TRAIN_MONTHS,
    VALIDATION_MONTHS,
    regime_for_train_month,
    regime_for_validation_month,
)
from ml_filter.dataset_proposta import _simboli_con_giornaliere  # noqa: E402
from ml_filter.dataset_escursione import CASI, mese  # noqa: E402
from ml_filter.escursione import EscursioneFilteredStrategy, EscursionePredictor  # noqa: E402

D = Decimal


def _ms(ts: int) -> int:
    """Binance Vision: millisecondi fino al 2024-04, microsecondi dopo."""
    return ts // 1000 if ts > 10 ** 15 else ts


def _worker(job: dict) -> dict:
    sym = job["sym"]
    month = job["month"]
    caso = job["caso"]
    t0 = time.perf_counter()
    cfg = se.load_config()
    fp = es.build_filter_params(cfg)
    fee, slip = D(job["fee"]), D(job["slip"])
    bars, _used = es.load_symbol_bars(Path(job["data_dir"]), job.get("zip_sym", sym + "USDT"),
                                      [month], None)
    if not bars:
        return {"symbol": sym, "bars": 0, "seconds": 0.0,
                "events_base": [], "events_filt": []}
    for b in bars:
        b["ts"] = _ms(int(b["ts"]))
    bars = ec.agg_bars(bars, job["tf_min"])

    dati = mese(sym, month, None)
    righe = dati["righe"]
    feats_by_ts = {int(r["ts"]): {k: v for k, v in r.items() if k != "ts"} for r in righe}
    predictor = EscursionePredictor(ModelStore(job["models_dir"]))
    if righe:
        predictor.validate(caso, feats_by_ts[int(righe[0]["ts"])])

    # istanze nuove per ogni simulazione: le strategie hanno stato interno
    events_base = ps.run_trades_ts(
        ec.make_strategy(job["sep"], job["tf_min"]), bars, sym, fp, fee, slip)
    events_filt = ps.run_trades_ts(
        EscursioneFilteredStrategy(
            ec.make_strategy(job["sep"], job["tf_min"]),
            features_by_ts=feats_by_ts,
            caso=caso,
            predictor=predictor,
            threshold=job["threshold"],
            timeframe_minutes=job["tf_min"],
        ),
        bars, sym, fp, fee, slip,
    )
    return {"symbol": sym, "bars": len(bars), "seconds": round(time.perf_counter() - t0, 1),
            "events_base": events_base, "events_filt": events_filt}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--caso", default="caso2", choices=list(CASI))
    ap.add_argument("--split", default="train", choices=["train", "validation"])
    ap.add_argument("--symbols", default="all")
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--tf", default="60")
    ap.add_argument("--sep", default="30")
    ap.add_argument("--fee", default="0.0010")
    ap.add_argument("--slip", default="2")
    ap.add_argument("--threshold", type=float, default=None,
                    help="soglia sul P(caso); se omessa si usa la base_rate del modello")
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--limits", default="1,2,20")
    ap.add_argument("--out", default=str(ROOT / "reports" / "portfolio_escursione3g.json"))
    args = ap.parse_args()

    if args.threshold is None:
        _pred = EscursionePredictor(ModelStore(str(args.models_dir)))
        args.threshold = float(_pred.model(args.caso)[1].get("base_rate", 0.5))
        print(f"soglia = base_rate del modello {args.caso}: {args.threshold:.4f}", flush=True)

    tf_min = int(args.tf)
    data_dir = Path(args.data_dir)
    months = sorted(TRAIN_MONTHS if args.split == "train" else VALIDATION_MONTHS)
    resolver = regime_for_train_month if args.split == "train" else regime_for_validation_month

    if args.symbols == "all":
        syms = sorted(s for s in _simboli_con_giornaliere()
                      if any((data_dir / f"{s}USDT" / f"{s}USDT-1m-{m}.zip").is_file() for m in months))
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    params = {"caso": args.caso, "timeframe_min": tf_min, "sep": args.sep, "fee": args.fee,
              "slip": args.slip, "threshold": args.threshold, "models_dir": str(args.models_dir),
              "capital": args.capital, "limits": [int(x) for x in args.limits.split(",") if x.strip()]}
    state: dict = {"params": params, "splits": {}}
    if out_path.exists():
        try:
            caricato = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            caricato = None
        if caricato and caricato.get("params") == params:
            state = caricato
        elif caricato:
            print("checkpoint con parametri diversi: riparto da capo", flush=True)

    split_state = state["splits"].setdefault(args.split, {"months": {}, "per_symbol": {}})
    print(f"=== portfolio_escursione  caso={args.caso}  split={args.split}  capitale={args.capital}  "
          f"limiti={params['limits']}  mesi={months}  coppie={len(syms)} ===", flush=True)

    def save() -> None:
        out_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    for month in months:
        reg = resolver(month)
        mstate = split_state["months"].setdefault(month, {"regime": reg.key, "per_symbol": {}})
        per = mstate["per_symbol"]
        todo = [s for s in syms if s not in per]
        if todo:
            t0 = time.perf_counter()
            with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(todo)))) as ex:
                futs = {ex.submit(_worker, {
                    "sym": s, "month": month, "caso": args.caso, "data_dir": str(data_dir),
                    "models_dir": args.models_dir, "tf_min": tf_min, "sep": args.sep,
                    "fee": args.fee, "slip": args.slip, "threshold": args.threshold,
                }): s for s in todo}
                for fut in as_completed(futs):
                    sym = futs[fut]
                    try:
                        per[sym] = fut.result()
                    except Exception as e:  # noqa: BLE001
                        print(f"[{month} {sym}] ERRORE: {e!r}", flush=True)
                        continue
                    save()
            print(f"[{month}] {reg.key}: {len(todo)} coppie in "
                  f"{round(time.perf_counter() - t0, 1)}s", flush=True)
        split_state["per_symbol"].setdefault(month, {}).update(per)
        save()

    # --- simulazione portafoglio per ogni limite
    base_ev: list[dict] = []
    filt_ev: list[dict] = []
    for month, mstate in split_state["months"].items():
        for sym, r in mstate["per_symbol"].items():
            base_ev.extend(r.get("events_base", []))
            filt_ev.extend(r.get("events_filt", []))
    mc_base = ps.max_concurrent(base_ev) if base_ev else (0, 0.0)
    mc_filt = ps.max_concurrent(filt_ev) if filt_ev else (0, 0.0)
    sim: dict = {"base": {}, "filtro": {}}
    for L in params["limits"]:
        sim["base"][str(L)] = ps.simulate(base_ev, args.capital, L)
        sim["filtro"][str(L)] = ps.simulate(filt_ev, args.capital, L)
    split_state["portfolio"] = {"capital": args.capital, "events": {
        "base": len(base_ev), "filtro": len(filt_ev)},
        "max_concurrent": {"base": [mc_base[0], round(mc_base[1], 2)],
                           "filtro": [mc_filt[0], round(mc_filt[1], 2)]},
        "sim": sim}
    save()

    print(f"\n=== PORTAFOGLIO {args.split}  (capitale {args.capital:.0f}, "
          f"posizioni parallele, allocazione = equity / limite) ===", flush=True)
    print(f"  posizioni massime insieme senza limite: base {mc_base[0]} (media {mc_base[1]:.1f})  "
          f"filtro {mc_filt[0]} (media {mc_filt[1]:.1f})", flush=True)
    print(f"  {'limite':>6} | {'base tr':>7} {'salt':>5} {'reso%':>8} {'maxDD%':>7} | "
          f"{'filtro tr':>9} {'salt':>5} {'reso%':>8} {'maxDD%':>7}", flush=True)
    for L in params["limits"]:
        b = sim["base"][str(L)]
        f = sim["filtro"][str(L)]
        print(f"  {L:>6} | {b['taken']:>7} {b['skipped']:>5} {b['ret_pct']:>8.2f} {b['max_dd_pct']:>7.2f} | "
              f"{f['taken']:>9} {f['skipped']:>5} {f['ret_pct']:>8.2f} {f['max_dd_pct']:>7.2f}", flush=True)
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
