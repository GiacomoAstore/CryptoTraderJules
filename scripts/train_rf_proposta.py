"""
Addestra i QUATTRO Random Forest "tabella proposta", uno per regime di mercato.

Dati: SOLO il primo set (4 mesi di addestramento: 2025-09, 2026-02, 2026-08,
2026-11, un mese per regime), letti dal DB `finance_mysql` con
`MarketDataRepository.caratteristiche_proposta`: 36 colonne della tabella
proposta (9 funzioni x 4 orizzonti 1h/4h/1d/3d) + 4 colonne uno-a-uno del
regime indicato a mano.  I 4 mesi di validazione non sono toccati.

  python scripts/train_rf_proposta.py --workers 8
  python scripts/train_rf_proposta.py --trees 50 --symbols BTC,ETH     # prova rapida

Uscita: signal_engine/ml_filter/models/proposta_<regime>.joblib + .json
        e il riepilogo in reports/rf_proposta_training.json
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
from ml_filter.proposta import PROPOSTA_FEATURE_NAMES, model_key  # noqa: E402
from ml_filter.trainer_proposta import PropostaTrainer  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description="Addestramento 4 RF per regime (tabella proposta dal DB)")
    ap.add_argument("--models-dir", default=str(ModelStore().models_dir))
    ap.add_argument("--out", default=str(ROOT / "reports" / "rf_proposta_training.json"))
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
    trainer = PropostaTrainer(store=store, params=params, workers=args.workers, symbols=simboli)

    t0 = time.perf_counter()
    print(f"=== train_rf_proposta  modelli={store.models_dir}  feature={len(PROPOSTA_FEATURE_NAMES)} ===",
          flush=True)
    r = trainer.fit()
    for key, m in r["models"].items():
        h = m["holdout"]
        print(f"{key:<18} mese {m['train_month']}  righe {m['rows']:>5}  up {m['up_rate']*100:.1f}%  "
              f"coppie {len(m['symbols'])}  holdout acc {h.get('accuracy', 0)*100:.1f}%  "
              f"auc {h.get('auc', float('nan')):.3f}  -> {Path(m['path']).name}", flush=True)
        top = sorted(m["feature_importances"].items(), key=lambda kv: -kv[1])[:6]
        print("  importanze: " + ", ".join(f"{k} {v:.3f}" for k, v in top), flush=True)
    print(f"\ntotale righe {r['rows']}  up {r['up_rate']*100:.1f}%  "
          f"coppie {len(r['symbols'])}  tempo {round(time.perf_counter() - t0, 1)}s", flush=True)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "params": {"models_dir": str(store.models_dir),
                   "set": "primo set (4 mesi di addestramento, un mese per regime)",
                   "sorgente": "DB finance_mysql (ASSET_VALORI_MINUTO + ASSET_VALORI)",
                   "feature": "tabella proposta: 9 funzioni x 4 orizzonti + regime uno-a-uno",
                   "symbols": simboli, "trees": args.trees or None, "depth": args.depth or None},
        "models": {k: v for k, v in r["models"].items()},
        "rows": r["rows"], "up_rate": r["up_rate"], "per_regime": r["per_regime"],
        "per_pair": r["per_pair"], "symbols": r["symbols"], "months": r["months"],
        "features": r["features"],
        "keys": {k: model_key(k) for k in r["models"]},
    }
    out_path.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"scritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
