"""
Sweep della soglia del filtro escursione (caso 2) — quanti BUY passano e con che esito.

  python scripts/sweep_soglia_escursione.py --split train --soglie 0.5,0.45,0.4,0.35,0.3,0.25,0.2 --workers 12
  python scripts/sweep_soglia_escursione.py --split validation

Per ogni coppia-mese esegue UNA sola simulazione (strategia base) e registra, per ogni
segnale BUY con feature, la probabilita' P(caso) del modello (dict "sym:ts" -> prob).
Con gli eventi base (entry_ts, pnl_bps, side) si stima l'effetto di QUALSIASI soglia
senza rifare le simulazioni: un trade base resta se e' SELL, o se e' BUY senza prob
(astensione, feature mancante), o se P >= soglia.

ATTENZIONE - e' una stima, non il risultato filtrato esatto. In una run davvero
filtrata un ingresso BUY vetato libera la strategia, che puo' poi aprire un trade
successivo che nel percorso base non esiste (dipendenza dal percorso).  Lo sweep
serve a leggere la distribuzione delle probabilita' e il segnale di tendenza della
soglia; il numero di verdetto e' quello di eval_rf_escursione.py --threshold <s>,
che rifa' la simulazione con il filtro dentro la strategia.

Uscita: reports/sweep_soglia_escursione.json (eventi, prob, statistiche per soglia).
Riprende dal checkpoint: rilanciare non rifa' le coppie gia' fatte.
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
from ml_filter.proposta import ORA_MS  # noqa: E402

D = Decimal


class _Registra(EscursioneFilteredStrategy):
    """Strategia base che registra P(caso) su ogni segnale BUY e non veta nulla.

    Con ``threshold=0`` decide() ammette sempre (p < 0 mai): gli eventi prodotti sono
    esattamente quelli della strategia base.  ``probs`` mappa ts del tick -> prob.
    """

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.probs: dict[int, float] = {}

    def generate_signal(self, tick, context):
        sig = self.inner.generate_signal(tick, context)
        if sig is None:
            return None
        if sig.direction == "BUY":
            feats = self._by_hour.get(int(tick["timestamp_ms"]) // ORA_MS - 1)
            if feats is not None:
                try:
                    self.probs[int(tick["timestamp_ms"])] = self.predictor.prob(self.caso, feats)
                except KeyError:
                    pass
        return sig


def _ms(ts: int) -> int:
    return ts // 1000 if ts > 10 ** 15 else ts


def _worker(job: dict) -> dict:
    sym, month, caso = job["sym"], job["month"], job["caso"]
    t0 = time.perf_counter()
    cfg = se.load_config()
    fp = es.build_filter_params(cfg)
    fee, slip = D(job["fee"]), D(job["slip"])
    bars, _used = es.load_symbol_bars(Path(job["data_dir"]), job.get("zip_sym", sym + "USDT"),
                                      [month], None)
    if not bars:
        return {"symbol": sym, "bars": 0, "seconds": 0.0, "events": [], "probs": {}}
    for b in bars:
        b["ts"] = _ms(int(b["ts"]))
    bars = ec.agg_bars(bars, job["tf_min"])

    dati = mese(sym, month, None)
    righe = dati["righe"]
    feats_by_ts = {int(r["ts"]): {k: v for k, v in r.items() if k != "ts"} for r in righe}
    predictor = EscursionePredictor(ModelStore(job["models_dir"]))
    if righe:
        predictor.validate(caso, feats_by_ts[int(righe[0]["ts"])])

    rec = _Registra(
        ec.make_strategy(job["sep"], job["tf_min"]),
        features_by_ts=feats_by_ts, caso=caso, predictor=predictor,
        threshold=0.0, timeframe_minutes=job["tf_min"],
    )
    events = ps.run_trades_ts(rec, bars, sym, fp, fee, slip)
    return {"symbol": sym, "bars": len(bars), "seconds": round(time.perf_counter() - t0, 1),
            "events": events,
            "probs": {f"{sym}:{k}": v for k, v in rec.probs.items()}}


# ------------------------------------------------------------------ statistiche
def _stat(ev: list[dict]) -> dict:
    pnl = [float(e["pnl_bps"]) for e in ev]
    n = len(pnl)
    if not n:
        return {"trades": 0, "expectancy_bps": 0.0, "win_rate": 0.0, "pf": 0.0, "sum_bps": 0.0}
    wins = sum(1 for x in pnl if x > 0)
    gain = sum(x for x in pnl if x > 0)
    loss = -sum(x for x in pnl if x < 0)
    return {"trades": n, "expectancy_bps": round(sum(pnl) / n, 2),
            "win_rate": round(100 * wins / n, 1),
            "pf": round(gain / loss, 2) if loss > 0 else 0.0,
            "sum_bps": round(sum(pnl), 1)}


def _filtra(ev: list[dict], probs: dict[str, float], s: float) -> list[dict]:
    out = []
    for e in ev:
        if e.get("side") != "BUY":
            out.append(e)
            continue
        p = probs.get(f"{e['sym']}:{e['entry_ts']}")
        if p is None or p >= s:      # astensione (senza feature) -> passa
            out.append(e)
    return out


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
    ap.add_argument("--workers", type=int, default=12)
    ap.add_argument("--capital", type=float, default=100.0)
    ap.add_argument("--limite", type=int, default=20)
    ap.add_argument("--soglie", default="0.5,0.45,0.4,0.35,0.3,0.25,0.2")
    ap.add_argument("--out", default=str(ROOT / "reports" / "sweep_soglia_escursione3g.json"))
    args = ap.parse_args()

    tf_min = int(args.tf)
    data_dir = Path(args.data_dir)
    months = sorted(TRAIN_MONTHS if args.split == "train" else VALIDATION_MONTHS)
    resolver = regime_for_train_month if args.split == "train" else regime_for_validation_month
    soglie = [float(x) for x in args.soglie.split(",") if x.strip()]

    if args.symbols == "all":
        syms = sorted(s for s in _simboli_con_giornaliere()
                      if any((data_dir / f"{s}USDT" / f"{s}USDT-1m-{m}.zip").is_file() for m in months))
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    params = {"caso": args.caso, "timeframe_min": tf_min, "sep": args.sep, "fee": args.fee,
              "slip": args.slip, "models_dir": str(args.models_dir)}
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

    split_state = state["splits"].setdefault(args.split, {"months": {}})
    print(f"=== sweep_soglia  caso={args.caso}  split={args.split}  soglie={soglie}  "
          f"mesi={months}  coppie={len(syms)} ===", flush=True)

    def save() -> None:
        out_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    for month in months:
        mstate = split_state["months"].setdefault(month, {"per_symbol": {}})
        mstate.setdefault("regime", resolver(month).key)
        per = mstate["per_symbol"]
        todo = [s for s in syms if s not in per]
        if todo:
            t0 = time.perf_counter()
            with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(todo)))) as ex:
                futs = {ex.submit(_worker, {
                    "sym": s, "month": month, "caso": args.caso, "data_dir": str(data_dir),
                    "models_dir": args.models_dir, "tf_min": tf_min, "sep": args.sep,
                    "fee": args.fee, "slip": args.slip,
                }): s for s in todo}
                for fut in as_completed(futs):
                    sym = futs[fut]
                    try:
                        per[sym] = fut.result()
                    except Exception as e:  # noqa: BLE001
                        print(f"[{month} {sym}] ERRORE: {e!r}", flush=True)
                        continue
                    save()
            print(f"[{month}] {mstate['regime']}: {len(todo)} coppie in "
                  f"{round(time.perf_counter() - t0, 1)}s", flush=True)
        save()

    # ------------------------------------------------------------------ sweep
    all_ev: list[dict] = []
    all_probs: dict[str, float] = {}
    for month, mstate in split_state["months"].items():
        for sym, r in mstate["per_symbol"].items():
            all_ev.extend(r.get("events", []))
            all_probs.update(r.get("probs", {}))

    # distribuzione delle prob su tutti i segnali BUY con feature
    vals = sorted(all_probs.values())
    dist: dict = {"n": len(vals)}
    if vals:
        for q in (0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99):
            dist[f"q{int(q*100)}"] = round(vals[min(len(vals) - 1, int(q * len(vals)))], 4)
        dist["min"] = round(vals[0], 4)
        dist["max"] = round(vals[-1], 4)
        dist["media"] = round(sum(vals) / len(vals), 4)
        dist["sopra_0.5"] = sum(1 for v in vals if v >= 0.5)

    print(f"\n=== distribuzione P({args.caso}) sui {dist['n']} segnali BUY con feature ===", flush=True)
    print("  " + "  ".join(f"{k}={v}" for k, v in dist.items()), flush=True)

    res: dict = {"dist": dist, "base": _stat(all_ev), "per_soglia": {}}
    res["base"]["sim"] = ps.simulate(all_ev, args.capital, args.limite)
    print(f"\n  base: trade {res['base']['trades']}  E {res['base']['expectancy_bps']}  "
          f"win {res['base']['win_rate']}%  PF {res['base']['pf']}  "
          f"reso {res['base']['sim']['ret_pct']}%", flush=True)
    print(f"\n  {'soglia':>7} {'passati':>8} {'trade':>6} {'E bps':>8} {'win%':>6} {'PF':>6} "
          f"{'reso%':>8} {'cap EUR':>8} {'maxDD%':>7}", flush=True)
    for s in soglie:
        ev_s = _filtra(all_ev, all_probs, s)
        st = _stat(ev_s)
        st["sim"] = ps.simulate(ev_s, args.capital, args.limite)
        st["soglia"] = s
        res["per_soglia"][str(s)] = st
        print(f"  {s:>7.2f} {st['trades']:>8} {st['trades']:>6} {st['expectancy_bps']:>8.2f} "
              f"{st['win_rate']:>6.1f} {st['pf']:>6.2f} {st['sim']['ret_pct']:>8.2f} "
              f"{st['sim'].get('final_equity', args.capital):>8.2f} {st['sim']['max_dd_pct']:>7.2f}",
              flush=True)

    split_state["sweep"] = res
    save()
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
