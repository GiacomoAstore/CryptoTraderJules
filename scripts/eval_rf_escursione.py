"""
Test del filtro Random Forest sul BIAS DI ESCURSIONE (caso2 / caso3 / specchio).

  python scripts/eval_rf_escursione.py --caso caso2 --split train --workers 12 --fresh
  python scripts/eval_rf_escursione.py --caso caso2 --split validation --workers 12

split train      : primo set (4 mesi di addestramento).  Il modello ha visto
                   questi mesi.
split validation : secondo set (4 mesi di validazione).  SOLA INFERENZA: lo
                   stesso modello, mai entrato in contatto con questi mesi.

Stessa strategia e parametri di eval_rf_filter / eval_rf_single / eval_rf_proposta /
eval_rf_volatilita: EMACandleStrategy B (EMA 5/13 su close di candele 60m, soglia
30 bps), SL 1.8 ATR, TP 3.5 ATR, EOD, fee 0,10% per lato, slippage 2 bps.  Feature:
le 36 colonne multi-orizzonte della tabella proposta (senza `regime_*`), lette dal
DB `finance_mysql`.  Un BUY passa solo se P(caso) >= --threshold; i SELL passano.

Caso 2 = bias di escursione > 1/3 (salita > 2x discesa) nelle 72 ore [t1, t1+72h)
(3 giorni).  Soglia di default = base_rate del modello (--threshold per forzarla).
Uscita: reports/eval_rf_escursione3g.json (checkpoint per coppia, --fresh per azzerare).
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
    ModelStore,
    TRAIN_MONTHS,
    VALIDATION_MONTHS,
    regime_for_train_month,
    regime_for_validation_month,
)
from ml_filter.dataset_escursione import CASI  # noqa: E402
from ml_filter.dataset_proposta import _simboli_con_giornaliere  # noqa: E402
from ml_filter.dataset_escursione import mese  # noqa: E402
from ml_filter.escursione import (  # noqa: E402
    EscursioneFilteredStrategy,
    EscursionePredictor,
    etichetta_descrizione,
)
from eval_rf_filter import _aggregate, _pack  # noqa: E402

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
    bars, used = es.load_symbol_bars(Path(job["data_dir"]), job.get("zip_sym", sym + "USDT"),
                                     [month], None)
    if not bars:
        return {"symbol": sym, "bars": 0, "files": used, "seconds": 0.0}
    for b in bars:
        b["ts"] = _ms(int(b["ts"]))
    bars = ec.agg_bars(bars, job["tf_min"])

    baseline = ec.make_strategy(job["sep"], job["tf_min"])

    # righe 36 colonne (senza regime): il regime resta solo etichetta del mese nel report
    dati = mese(sym, month, None)
    righe = dati["righe"]
    feats_by_ts = {int(r["ts"]): {k: v for k, v in r.items() if k != "ts"} for r in righe}
    etichette = dati["etichette"][caso]

    predictor = EscursionePredictor(ModelStore(job["models_dir"]))
    if righe:
        # fallisce subito, con messaggio chiaro, se il modello manca o ha altre colonne
        predictor.validate(caso, feats_by_ts[int(righe[0]["ts"])])
    inner = ec.make_strategy(job["sep"], job["tf_min"])
    filtered = EscursioneFilteredStrategy(
        inner,
        features_by_ts=feats_by_ts,
        caso=caso,
        predictor=predictor,
        threshold=job["threshold"],
        timeframe_minutes=job["tf_min"],
    )

    controllo: dict = {"rows": 0}
    try:
        xs: list[dict[str, float]] = []
        ys: list[int] = []
        for ts, feats in feats_by_ts.items():
            etichetta = etichette.get(ts)
            if etichetta is None:
                continue
            xs.append(feats)
            ys.append(int(etichetta))
        if xs:
            proba = [predictor.prob(caso, f) for f in xs]
            from sklearn.metrics import roc_auc_score

            pred = [1 if p >= job["threshold"] else 0 for p in proba]
            controllo = {
                "rows": len(ys),
                "accuracy": round(sum(1 for p, y in zip(pred, ys) if p == y) / len(ys), 4),
                "base_rate": round(sum(ys) / len(ys), 4),
                "pred_rate": round(sum(pred) / len(pred), 4),
                "auc": round(float(roc_auc_score(ys, proba)), 4) if len(set(ys)) > 1 else None,
            }
    except Exception as e:  # noqa: BLE001
        controllo = {"rows": 0, "errore": repr(e)}

    if job.get("portfolio"):
        import portfolio_sim as ps

        # Le strategie hanno stato interno: istanze nuove per ogni simulazione.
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
        pack_base = _pack(es.run_strategy_trades(baseline, bars, sym, fp, fee, slip))
        pack_filt = _pack(es.run_strategy_trades(filtered, bars, sym, fp, fee, slip))
        return {
            "symbol": sym, "bars": len(bars), "files": used, "feature_rows": len(righe),
            "seconds": round(time.perf_counter() - t0, 1),
            "baseline": pack_base,
            "filtered": pack_filt,
            "events_base": events_base,
            "events_filt": events_filt,
            "engine_check": {"base": len(events_base) == pack_base["trades"],
                             "filt": len(events_filt) == pack_filt["trades"]},
            "filter": dict(filtered.stats),
            "label_check": controllo,
        }
    trades_base = es.run_strategy_trades(baseline, bars, sym, fp, fee, slip)
    trades_filt = es.run_strategy_trades(filtered, bars, sym, fp, fee, slip)

    return {
        "symbol": sym,
        "bars": len(bars),
        "files": used,
        "feature_rows": len(righe),
        "seconds": round(time.perf_counter() - t0, 1),
        "baseline": _pack(trades_base),
        "filtered": _pack(trades_filt),
        "filter": dict(filtered.stats),
        "label_check": controllo,
    }


def _agg_label_check(per: dict[str, dict], caso: str, in_sample: bool) -> dict:
    """``label_check`` pesato per righe su un insieme di coppie-mese.

    ``auc_media_pesata`` si calcola sulle sole coppie che hanno entrambe le
    classi (``auc_coppie`` su ``auc_coppie_tot``); ``errors`` conta le coppie
    il cui label_check e' fallito, che altrimenti sparirebbero in silenzio.
    """
    lcs = [r["label_check"] for r in per.values() if r.get("label_check", {}).get("rows")]
    errori = sum(1 for r in per.values() if r.get("label_check", {}).get("errore"))
    if not lcs:
        return {"caso": caso, "rows": 0, "in_sample": in_sample, "errors": errori}
    tot = sum(x["rows"] for x in lcs)
    out: dict = {
        "caso": caso, "rows": tot,
        "accuracy": round(sum(x["accuracy"] * x["rows"] for x in lcs) / tot, 4),
        "base_rate": round(sum(x["base_rate"] * x["rows"] for x in lcs) / tot, 4),
        "pred_rate": round(sum(x["pred_rate"] * x["rows"] for x in lcs) / tot, 4),
        "in_sample": in_sample, "errors": errori,
    }
    con_auc = [x for x in lcs if x.get("auc") is not None]
    if con_auc:
        n = sum(x["rows"] for x in con_auc)
        out["auc_media_pesata"] = round(sum(x["auc"] * x["rows"] for x in con_auc) / n, 4)
        out["auc_coppie"] = len(con_auc)
        out["auc_coppie_tot"] = len(lcs)
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--caso", default="caso2", choices=list(CASI))
    ap.add_argument("--split", default="train", choices=["train", "validation"])
    ap.add_argument("--months", default="", help="filtro sui mesi dello split scelto")
    ap.add_argument("--symbols", default="all", help="'all' (decise dal DB) o elenco con virgole")
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--tf", default="60")
    ap.add_argument("--sep", default="30")
    ap.add_argument("--fee", default="0.0010")
    ap.add_argument("--slip", default="2")
    ap.add_argument("--threshold", type=float, default=None,
                    help="soglia sul P(caso); se omessa si usa la base_rate del modello")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--out", default=str(ROOT / "reports" / "eval_rf_escursione3g.json"))
    ap.add_argument("--portfolio", action="store_true",
                    help="calcola anche il rendimento su capitale (portafoglio, come portfolio_sim.py)")
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--limits", default="1,2,20")
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()

    if args.threshold is None:
        _pred = EscursionePredictor(ModelStore(str(args.models_dir)))
        args.threshold = float(_pred.model(args.caso)[1].get("base_rate", 0.5))
        print(f"soglia = base_rate del modello {args.caso}: {args.threshold:.4f}", flush=True)

    tf_min = int(args.tf)
    data_dir = Path(args.data_dir)
    resolver = regime_for_train_month if args.split == "train" else regime_for_validation_month

    if args.months:
        months = []
        for m in args.months.split(","):
            m = m.strip()
            if m:
                resolver(m)
                months.append(m)
    else:
        months = sorted(TRAIN_MONTHS if args.split == "train" else VALIDATION_MONTHS)

    if args.symbols == "all":
        syms = sorted(s for s in _simboli_con_giornaliere()
                      if any((data_dir / f"{s}USDT" / f"{s}USDT-1m-{m}.zip").is_file() for m in months))
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    state: dict = {"params": {"caso": args.caso,
                              "timeframe_min": tf_min, "sep": args.sep, "fee": args.fee,
                              "slip": args.slip, "threshold": args.threshold,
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

    print(f"=== eval_rf_escursione  caso={args.caso}  split={args.split}  mesi={months}  "
          f"tf={tf_min}m sep={args.sep}  fee={args.fee}/lato slip={args.slip}  "
          f"soglia={args.threshold}  coppie={len(syms)} ===\n{etichetta_descrizione(args.caso)}",
          flush=True)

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
                        "sym": s, "month": month, "caso": args.caso,
                        "data_dir": str(data_dir), "models_dir": args.models_dir,
                        "tf_min": tf_min, "sep": args.sep, "fee": args.fee,
                        "slip": args.slip, "threshold": args.threshold,
                        "portfolio": args.portfolio,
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
            print(f"[{month}] {reg.key}: {len(todo)} coppie in {round(time.perf_counter() - t0, 1)}s",
                  flush=True)
        agg = _aggregate(per)
        agg["label_check"] = _agg_label_check(per, args.caso, args.split == "train")
        if agg["label_check"].get("errors"):
            print(f"  ATTENZIONE: label_check in errore per {agg['label_check']['errors']} coppie "
                  f"su {len(per)}", flush=True)
        mstate["aggregate"] = agg
        save()
        b, f, s = agg["baseline"], agg["filtered"], agg["signals"]
        lc = agg.get("label_check", {})
        auc_txt = lc.get("auc_media_pesata", float("nan"))
        tag = " (in campione)" if args.split == "train" else ""
        print(f"  {month} {reg.key:<18} base {b['trades']:>4} tr  E {b['expectancy_bps']:>7.2f}  |  "
              f"filtro {f['trades']:>4} tr  E {f['expectancy_bps']:>7.2f}  "
              f"(vetati {s['vetoed']}/{s['buy']})  auc~ {auc_txt:.3f}{tag}",
              flush=True)

    all_per: dict[str, dict] = {}
    for month, mstate in split_state["months"].items():
        for sym, r in mstate.get("per_symbol", {}).items():
            all_per[f"{month}:{sym}"] = r
    if args.portfolio:
        import portfolio_sim as ps

        capital = float(args.capital)
        limiti = [int(x) for x in args.limits.split(",") if x.strip()]
        port: dict = {}
        for nome, chiave in (("baseline", "events_base"), ("filtered", "events_filt")):
            eventi: list[dict] = []
            for month, mstate in split_state["months"].items():
                for sym, r in mstate.get("per_symbol", {}).items():
                    eventi.extend(r.get(chiave, []))
            port[nome] = {"trades": len(eventi),
                          "sim": {str(L): ps.simulate(eventi, capital, L) for L in limiti}}
        split_state["portfolio"] = {"capital": capital, **port}
        save()
        print(f"\n=== PORTAFOGLIO {args.split} (capitale {capital:.0f}, allocazione = equity / limite) ===")
        for L in limiti:
            b = port["baseline"]["sim"][str(L)]
            f = port["filtered"]["sim"][str(L)]
            print(f"  limite {L:>2}: base {b['taken']:>3} tr  {b['ret_pct']:>8.2f}%  "
                  f"(max dd {b['max_dd_pct']:>5.2f}%)  |  filtro {f['taken']:>3} tr  "
                  f"{f['ret_pct']:>8.2f}%  (max dd {f['max_dd_pct']:>5.2f}%)", flush=True)
    split_state["aggregate"] = _aggregate(all_per)
    split_state["aggregate"]["label_check"] = _agg_label_check(all_per, args.caso, args.split == "train")
    save()
    a = split_state["aggregate"]
    print(f"\n=== AGGREGATO {args.split} ===")
    for k in ("baseline", "filtered"):
        x = a[k]
        print(f"  {k:<9} trade {x['trades']:>4}  E {x['expectancy_bps']:>7.2f}  win {x['win_rate']:>5.1f}%  "
              f"PF {x['profit_factor']:>5.2f}  somma {x['sum_pnl_bps']:>8.1f} bps")
    print(f"  segnali: BUY {a['signals']['buy']}  vetati {a['signals']['vetoed']}  "
          f"astensione {a['signals']['abstain']}  (su {a['signals']['signals']} segnali)")
    lc = a.get("label_check", {})
    if lc.get("rows"):
        print(f"  label_check {lc['caso']}: righe {lc['rows']}  base {lc['base_rate']*100:.1f}%  "
              f"acc {lc['accuracy']*100:.1f}%  pred {lc['pred_rate']*100:.1f}%  "
              f"auc {lc.get('auc_media_pesata', float('nan')):.3f} "
              f"({lc.get('auc_coppie', 0)}/{lc.get('auc_coppie_tot', 0)} coppie)")
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
