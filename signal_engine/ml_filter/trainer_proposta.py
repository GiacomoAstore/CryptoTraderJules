"""Addestramento dei quattro Random Forest "tabella proposta", uno per regime.

Legge SOLO il primo set (``dataset_proposta.training_dataset_proposta``): un
mese per regime, come il primo esperimento del filtro.  Per ogni regime:

* il modello ``proposta_<regime>`` e' un ``RandomForestClassifier`` con gli
  stessi iperparametri del primo filtro (``trainer.DEFAULT_PARAMS``);
* diagnostica interna cronologica: per ogni coppia si addestra sul primo 70%
  delle ore del mese e si prova sull'ultimo 30%;
* poi si riaddestra su tutte le righe del mese e si salva in ``ModelStore``.

I 4 mesi del secondo set non sono raggiungibili da qui.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, roc_auc_score

from .dataset_proposta import training_dataset_proposta
from .model_store import ModelStore
from .proposta import PROPOSTA_FEATURE_NAMES, model_key
from .regimes import REGIME_KEYS, regime, train_month
from .trainer import DEFAULT_PARAMS, _prob_up


class PropostaTrainer:
    """Addestra e salva i 4 modelli (uno per regime) sulla tabella proposta."""

    def __init__(
        self,
        store: ModelStore | None = None,
        params: dict[str, Any] | None = None,
        workers: int = 8,
        symbols: list[str] | None = None,
        dsn: str | None = None,
    ):
        self.store = store or ModelStore()
        self.params = {**DEFAULT_PARAMS, **(params or {})}
        self.workers = workers
        self.symbols = symbols
        self.dsn = dsn

    def _holdout(self, X: np.ndarray, y: np.ndarray, pairs: list[str]) -> dict[str, Any]:
        """Test cronologico interno: ultimo 30% delle ore di ogni coppia."""
        train_idx: list[int] = []
        test_idx: list[int] = []
        for pair in sorted(set(pairs)):
            idx = [i for i, p in enumerate(pairs) if p == pair]
            cut = int(len(idx) * 0.7)
            train_idx.extend(idx[:cut])
            test_idx.extend(idx[cut:])
        if not train_idx or not test_idx:
            return {"rows": 0}
        probe = RandomForestClassifier(**self.params).fit(X[train_idx], y[train_idx])
        pred = probe.predict(X[test_idx])
        y_test = y[test_idx]
        out: dict[str, Any] = {
            "rows": int(len(test_idx)),
            "accuracy": round(float(accuracy_score(y_test, pred)), 4),
            "balanced_accuracy": round(float(balanced_accuracy_score(y_test, pred)), 4),
            "up_rate": round(float(np.mean(y_test)), 4),
        }
        if len(set(y_test.tolist())) > 1:
            out["auc"] = round(float(roc_auc_score(y_test, _prob_up(probe, X[test_idx]))), 4)
        return out

    def fit(self, evaluate_holdout: bool = True) -> dict[str, Any]:
        ds = training_dataset_proposta(symbols=self.symbols, workers=self.workers, dsn=self.dsn)
        if ds["rows"] == 0:
            raise ValueError("nessuna riga di addestramento: controllare DB e simboli")
        mesi = np.asarray(ds["month"])
        coppie = np.asarray(ds["pair"])
        modelli: dict[str, Any] = {}
        for key in REGIME_KEYS:
            mese = train_month(key)
            maschera = mesi == mese
            X = ds["X"][maschera]
            y = ds["y"][maschera]
            if len(y) == 0:
                raise ValueError(f"nessuna riga per il regime {key} (mese {mese})")
            if len(set(y.tolist())) < 2:
                raise ValueError(f"etichetta costante per il regime {key}: impossibile addestrare")
            holdout: dict[str, Any] = {"rows": 0}
            if evaluate_holdout:
                holdout = self._holdout(X, y, coppie[maschera].tolist())
            model = RandomForestClassifier(**self.params).fit(X, y)
            importances = {nome: round(float(w), 5)
                           for nome, w in zip(PROPOSTA_FEATURE_NAMES, model.feature_importances_)}
            metadata: dict[str, Any] = {
                "label": regime(key).label,
                "train_month": mese,
                "regime": key,
                "train_months": [mese],
                "symbols": sorted(set(coppie[maschera].tolist())),
                "rows": int(len(y)),
                "up_rate": round(float(np.mean(y)), 4),
                "features": list(PROPOSTA_FEATURE_NAMES),
                "params": {k: v for k, v in self.params.items() if k != "n_jobs"},
                "holdout": holdout,
                "feature_importances": importances,
            }
            path = self.store.save(model_key(key), model, metadata)
            modelli[key] = {**metadata, "path": str(path)}

        return {
            "rows": ds["rows"],
            "up_rate": round(ds["up_rate"], 4),
            "per_regime": ds["per_regime"],
            "per_pair": ds["per_pair"],
            "symbols": ds["symbols"],
            "months": ds["months"],
            "features": ds["features"],
            "models": modelli,
        }
