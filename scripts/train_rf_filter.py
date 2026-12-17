"""
Addestra i 4 modelli Random Forest del filtro (uno per regime di mercato).

SOLO primo set di dati: un mese per regime (2025-09, 2026-02, 2026-08, 2026-11)
x le coppie che hanno quel mese, candele 60m.  I 4 mesi di validazione (secondo
set: 2025-07, 2024-04, 2023-10, 2022-06) non sono raggiungibili da qui.

  python scripts/train_rf_filter.py
  python scripts/train_rf_filter.py --regime rialzo_pulito
  python scripts/train_rf_filter.py --models-dir signal_engine/ml_filter/models

Uscita: signal_engine/ml_filter/models/<regime>.joblib + <regime>.json
        e il riepilogo in reports/rf_filter_training.json
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from ml_filter import REGIME_KEYS, ModelStore  # noqa: E402
from ml_filter.dataset import DEFAULT_DATA_DIR  # noqa: E402
from ml_filter.trainer import RandomForestTrainer  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Addestramento RF per regime (solo primo set)")
    ap.add_argument("--regime", default="all", help="'all' oppure chiave singola/elenco con virgole")
    ap.add_argument("--data-dir", default=str(DEFAULT_DATA_DIR))
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--out", default=str(ROOT / "reports" / "rf_filter_training.json"))
    ap.add_argument("--trees", type=int, default=0, help="n_estimators (0 = default 300)")
    ap.add_argument("--depth", type=int, default=0, help="max_depth (0 = default 10)")
    args = ap.parse_args()

    keys = list(REGIME_KEYS) if args.regime == "all" else [k.strip() for k in args.regime.split(",") if k.strip()]
    params: dict = {}
    if args.trees > 0:
        params["n_estimators"] = args.trees
    if args.depth > 0:
        params["max_depth"] = args.depth

    store = ModelStore(args.models_dir)
    trainer = RandomForestTrainer(store=store, params=params, data_dir=Path(args.data_dir))

    t0 = time.perf_counter()
    results = []
    print(f"=== train_rf_filter  regimi={keys}  dati={args.data_dir}  modelli={store.models_dir} ===", flush=True)
    for key in keys:
        r = trainer.fit_regime(key)
        results.append(r)
        h = r["holdout"]
        print(
            f"[{key}] mese {r['train_month']}  righe {r['rows']}  coppie {r['symbols']}  "
            f"up {r['up_rate']*100:.1f}%  holdout acc {h.get('accuracy', 0)*100:.1f}%  "
            f"bal {h.get('balanced_accuracy', 0)*100:.1f}%  auc {h.get('auc', float('nan')):.3f}  "
            f"-> {Path(r['path']).name}",
            flush=True,
        )
        top = sorted(r["feature_importances"].items(), key=lambda kv: -kv[1])
        print("    importanze: " + ", ".join(f"{k} {v:.2f}" for k, v in top), flush=True)
    print(f"\ntempo: {round(time.perf_counter() - t0, 1)}s", flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    prev: list = []
    if out_path.exists():
        try:
            prev = json.loads(out_path.read_text(encoding="utf-8")).get("models", [])
        except Exception:  # noqa: BLE001
            prev = []
    merged = {m["regime"]: m for m in prev if isinstance(m, dict) and "regime" in m}
    for r in results:
        merged[r["regime"]] = {k: v for k, v in r.items() if k != "rows_per_pair"}
    payload = {
        "params": {"data_dir": str(args.data_dir), "models_dir": str(store.models_dir),
                   "set": "primo set (un mese per regime)"},
        "models": [merged[k] for k in REGIME_KEYS if k in merged],
    }
    out_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"scritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
