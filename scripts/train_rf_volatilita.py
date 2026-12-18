"""
Addestra il Random Forest UNICO sulla crescita della volatilita'.

Dati: SOLO il primo set (4 mesi di addestramento: 2025-09, 2026-02, 2026-08,
2026-11), letti dal DB `finance_mysql`: 36 colonne della tabella proposta
(9 funzioni x 4 orizzonti; le 4 `regime_*` sono state tolte il 18/12/2026).
Etichetta = 1 se la volatilita'
realizzata dell'ora successiva (60 minuti dopo la chiusura della candela) e'
maggiore di quella dell'ora precedente.  I 4 mesi di validazione non sono
toccati.

  python scripts/train_rf_volatilita.py --workers 12
  python scripts/train_rf_volatilita.py --trees 50 --symbols BTC,ETH   # prova rapida

Uscita: signal_engine/ml_filter/models/volatilita_single.joblib + .json
        e il riepilogo in reports/rf_volatilita_training.json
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
from ml_filter.trainer_volatilita import VolatilitaTrainer  # noqa: E402
from ml_filter.volatilita import MODEL_KEY, VOLATILITA_FEATURE_NAMES  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Addestramento RF unico sulla crescita della volatilita'")
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--out", default=str(ROOT / "reports" / "rf_volatilita_training.json"))
    ap.add_argument("--trees", type=int, default=0, help="n_estimators (0 = default 300)")
    ap.add_argument("--depth", type=int, default=0, help="max_depth (0 = default 6)")
    ap.add_argument("--symbols", default="", help="elenco separato da virgole (vuoto = deciso dal DB)")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    params: dict = {}
    if args.trees > 0:
        params["n_estimators"] = args.trees
    if args.depth > 0:
        params["max_depth"] = args.depth

    store = ModelStore(args.models_dir)
    simboli = [s.strip() for s in args.symbols.split(",") if s.strip()] or None
    trainer = VolatilitaTrainer(store=store, params=params, workers=args.workers, symbols=simboli)

    t0 = time.perf_counter()
    print(f"=== train_rf_volatilita  modelli={store.models_dir}  "
          f"feature={len(VOLATILITA_FEATURE_NAMES)} ===", flush=True)
    r = trainer.fit()
    h = r["holdout"]
    print(f"modello {MODEL_KEY}  righe {r['rows']:>5}  crescita {r['grow_rate']*100:.1f}%  "
          f"coppie {r['symbols']}  mesi {r['months']}", flush=True)
    print(f"  holdout: righe {h.get('rows', 0)}  acc {h.get('accuracy', 0)*100:.1f}%  "
          f"balanced {h.get('balanced_accuracy', 0)*100:.1f}%  "
          f"auc {h.get('auc', float('nan')):.3f}  crescita {h.get('grow_rate', 0)*100:.1f}%",
          flush=True)
    top = sorted(r["feature_importances"].items(), key=lambda kv: -kv[1])[:8]
    print("  importanze: " + ", ".join(f"{k} {v:.3f}" for k, v in top), flush=True)
    print(f"  per regime: {r['per_regime']}", flush=True)
    print(f"\ncoppie {len(r['symbols_list'])}  tempo {round(time.perf_counter() - t0, 1)}s",
          flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "params": {"models_dir": str(store.models_dir),
                   "set": "primo set (4 mesi di addestramento)",
                   "sorgente": "DB finance_mysql (ASSET_VALORI_MINUTO + ASSET_VALORI)",
                   "feature": "tabella proposta: 9 funzioni x 4 orizzonti + regime uno-a-uno",
                   "etichetta": "crescita volatilita' realizzata (std rendimenti 1m) ora t1 -> t1+60m vs ora precedente",
                   "symbols": simboli, "trees": args.trees or None, "depth": args.depth or None},
        "model_key": MODEL_KEY,
        "model": {k: v for k, v in r.items() if k not in ("per_pair", "per_regime", "months",
                                                          "symbols_list")},
        "rows": r["rows"], "grow_rate": r["grow_rate"],
        "per_regime": r["per_regime"], "per_pair": r["per_pair"],
        "symbols": r["symbols_list"], "months": r["months"], "features": r["features"],
    }
    out_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"scritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
