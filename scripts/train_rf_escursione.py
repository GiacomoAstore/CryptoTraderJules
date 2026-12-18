"""
Addestra i tre Random Forest sul bias di escursione (caso2, caso3, specchio).

Dati: SOLO il primo set (4 mesi di addestramento: 2025-09, 2026-02, 2026-08,
2026-11), letti dal DB `finance_mysql`: le 36 colonne multi-orizzonte della
tabella proposta (senza le 4 `regime_*`).  Etichette: la finestra [t1, t1+72h)
(3 giorni, orizzonte del filtro) con P = prezzo a t1, M = max, m = min,
bias = ((M-P)-(P-m))/(M-m):

  caso2    = 1 se bias > 1/3   (salita > 2x discesa)
  caso3    = 1 se bias > 1/2   (salita > 3x discesa)
  specchio = 1 se bias < -1/3  (discesa > 2x salita)

  python scripts/train_rf_escursione.py --workers 12
  python scripts/train_rf_escursione.py --cases caso2 --trees 50 --symbols BTC,ETH

Uscita: signal_engine/ml_filter/models/escursione3g_<caso>.joblib + .json
        e il riepilogo in reports/rf_escursione3g_training.json
        (i modelli a 1 ora escursione_<caso> restano intatti)
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from ml_filter import ModelStore  # noqa: E402
from ml_filter.dataset_escursione import CASI  # noqa: E402
from ml_filter.escursione import MODEL_KEYS  # noqa: E402
from ml_filter.trainer_escursione import EscursioneTrainer  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Addestramento RF sul bias di escursione (3 casi)")
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--out", default=str(ROOT / "reports" / "rf_escursione3g_training.json"))
    ap.add_argument("--cases", default=",".join(CASI), help="casi da addestrare (separati da virgola)")
    ap.add_argument("--trees", type=int, default=0, help="n_estimators (0 = default 300)")
    ap.add_argument("--depth", type=int, default=0, help="max_depth (0 = default 6)")
    ap.add_argument("--leaf", type=int, default=0, help="min_samples_leaf (0 = default 100)")
    ap.add_argument("--max-features", type=int, default=0,
                    help="max_features come numero di colonne (0 = default sqrt)")
    ap.add_argument("--step-hours", type=int, default=0,
                    help="tiene una riga ogni N ore per coppia-mese: finestre non "
                         "sovrapposte (0 = tutte le ore; 72 = una finestra intera)")
    ap.add_argument("--symbols", default="", help="elenco separato da virgole (vuoto = deciso dal DB)")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    casi = tuple(c.strip() for c in args.cases.split(",") if c.strip())
    for c in casi:
        if c not in CASI:
            raise SystemExit(f"caso sconosciuto '{c}'. Validi: {list(CASI)}")

    if args.step_hours < 0:
        raise SystemExit("--step-hours non puo' essere negativo")

    params: dict = {}
    if args.trees > 0:
        params["n_estimators"] = args.trees
    if args.depth > 0:
        params["max_depth"] = args.depth
    if args.leaf > 0:
        params["min_samples_leaf"] = args.leaf
    if args.max_features > 0:
        params["max_features"] = args.max_features

    store = ModelStore(args.models_dir)
    simboli = [s.strip() for s in args.symbols.split(",") if s.strip()] or None
    trainer = EscursioneTrainer(store=store, params=params, workers=args.workers,
                                symbols=simboli, casi=casi, passo_ore=args.step_hours)

    t0 = time.perf_counter()
    print(f"=== train_rf_escursione  modelli={store.models_dir}  casi={casi} ===", flush=True)
    r = trainer.fit()
    print(f"righe {r['rows']:>5}  coppie {len(r['symbols'])}  mesi {r['months']}", flush=True)
    for caso, m in r["casi"].items():
        h = m["holdout"]
        print(f"  {caso:<9} base {m['base_rate']*100:5.1f}%  holdout righe {h.get('rows', 0)}  "
              f"acc {h.get('accuracy', 0)*100:5.1f}%  bal {h.get('balanced_accuracy', 0)*100:5.1f}%  "
              f"auc {h.get('auc', float('nan')):.3f}  [in campione: il modello salvato vede anche le righe di prova]",
              flush=True)
        print("    importanze: " + ", ".join(f"{x['nome']} {x['peso']:.3f}"
                                               for x in m["top_features"]), flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "params": {"models_dir": str(store.models_dir),
                   "set": "primo set (4 mesi di addestramento)",
                   "sorgente": "DB finance_mysql (ASSET_VALORI_MINUTO + ASSET_VALORI)",
                   "feature": "tabella proposta: 9 funzioni x 4 orizzonti (36), senza regime",
                   "etichetta": ("bias di escursione delle 72 ore [t1, t1+72h) (3 giorni): "
                                 "caso2 >1/3, caso3 >1/2, specchio <-1/3"),
                   "symbols": simboli, "trees": args.trees or None, "depth": args.depth or None,
                   "leaf": args.leaf or None, "max_features": args.max_features or None,
                   "step_hours": args.step_hours or None},
        "model_keys": {c: MODEL_KEYS[c] for c in casi},
        "rows": r["rows"], "rates": r["rates"], "casi": r["casi"],
        "per_pair": r["per_pair"], "symbols": r["symbols"], "months": r["months"],
        "features": r["features"],
    }
    out_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"\ntempo {round(time.perf_counter() - t0, 1)}s  scritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
