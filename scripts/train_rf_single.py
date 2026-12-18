"""
Addestra il Random Forest UNICO del filtro (un solo modello per tutti i regimi).

Dati: SOLO il primo set (4 mesi di addestramento: 2025-09, 2026-02, 2026-08,
2026-11 x 17 coppie, candele 60m).  Feature: tutte le proprieta' della barra
oraria (prezzo, volume, orario) + regime indicato a mano, vedi
`signal_engine/ml_filter/features_single.py`.  I 4 mesi di validazione non sono
toccati.

  python scripts/train_rf_single.py --workers 17
  python scripts/train_rf_single.py --days 5 --trees 50     # prova rapida

Uscita: signal_engine/ml_filter/models/single.joblib + single.json
        e il riepilogo in reports/rf_single_training.json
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
from ml_filter.dataset import DEFAULT_DATA_DIR  # noqa: E402
from ml_filter.trainer_single import SINGLE_MODEL_KEY, SingleRandomForestTrainer  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Addestramento RF unico (solo primo set)")
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--out", default=str(ROOT / "reports" / "rf_single_training.json"))
    ap.add_argument("--trees", type=int, default=0, help="n_estimators (0 = default 300)")
    ap.add_argument("--depth", type=int, default=0, help="max_depth (0 = default 6)")
    ap.add_argument("--days", type=int, default=0, help="solo ultimi N giorni per coppia-mese (prova)")
    ap.add_argument("--workers", type=int, default=17)
    args = ap.parse_args()

    params: dict = {}
    if args.trees > 0:
        params["n_estimators"] = args.trees
    if args.depth > 0:
        params["max_depth"] = args.depth

    store = ModelStore(args.models_dir)
    trainer = SingleRandomForestTrainer(
        store=store, params=params, data_dir=Path(args.data_dir),
        days=args.days or None, workers=args.workers,
    )

    t0 = time.perf_counter()
    print(f"=== train_rf_single  dati={args.data_dir}  modelli={store.models_dir} ===", flush=True)
    r = trainer.fit()
    h = r["holdout"]
    print(f"unico: righe {r['rows']}  coppie {r['symbols']}  up {r['up_rate']*100:.1f}%  "
          f"holdout acc {h.get('accuracy', 0)*100:.1f}%  bal {h.get('balanced_accuracy', 0)*100:.1f}%  "
          f"auc {h.get('auc', float('nan')):.3f}  -> {Path(r['path']).name}", flush=True)
    print("  per regime: " + ", ".join(f"{k} {v}" for k, v in r["regimes_in_train"].items()), flush=True)
    top = sorted(r["feature_importances"].items(), key=lambda kv: -kv[1])
    print("  importanze: " + ", ".join(f"{k} {v:.3f}" for k, v in top), flush=True)
    print(f"\ntempo: {round(time.perf_counter() - t0, 1)}s", flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "params": {"data_dir": str(args.data_dir), "models_dir": str(store.models_dir),
                   "set": "primo set (4 mesi di addestramento, tutti i regimi)",
                   "days": args.days or None},
        "model_key": SINGLE_MODEL_KEY,
        "model": r,
    }
    out_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"scritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
