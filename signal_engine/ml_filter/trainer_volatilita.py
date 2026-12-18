"""Addestramento del Random Forest unico sulla CRESCITA della volatilita'.

Legge SOLO il primo set (4 mesi di addestramento, via
``dataset_volatilita.training_dataset_volatilita``).  Diagnostica interna
cronologica: per ogni coppia-mese si addestra sul primo 70% delle ore e si
prova sull'ultimo 30%; poi si riaddestra su tutte le righe e si salva il
modello in ``ModelStore`` sotto la chiave ``volatilita_single``.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, roc_auc_score

from .dataset_volatilita import training_dataset_volatilita
from .model_store import ModelStore
from .proposta import PROPOSTA_FEATURE_NAMES
from .trainer import DEFAULT_PARAMS, _prob_up
from .volatilita import MODEL_KEY


class VolatilitaTrainer:
    """Addestra e salva l'unico RandomForestClassifier sul label volatilita'."""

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

    def _holdout(self, X: np.ndarray, y: np.ndarray, keys: list[str]) -> dict[str, Any]:
        """Test cronologico interno: ultimo 30% delle ore di ogni coppia-mese."""
        train_idx: list[int] = []
        test_idx: list[int] = []
        for key in sorted(set(keys)):
            idx = [i for i, k in enumerate(keys) if k == key]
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
            "grow_rate": round(float(np.mean(y_test)), 4),
        }
        if len(set(y_test.tolist())) > 1:
            out["auc"] = round(float(roc_auc_score(y_test, _prob_up(probe, X[test_idx]))), 4)
        return out

    def fit(self, evaluate_holdout: bool = True) -> dict[str, Any]:
        ds = training_dataset_volatilita(symbols=self.symbols, workers=self.workers, dsn=self.dsn)
        X, y = ds["X"], ds["y"]
        if len(y) == 0:
            raise ValueError("nessuna riga di addestramento: controllare DB e simboli")
        if len(set(y.tolist())) < 2:
            raise ValueError("etichetta costante: impossibile addestrare")

        holdout: dict[str, Any] = {"rows": 0}
        if evaluate_holdout:
            keys = [f"{m}:{p}" for m, p in zip(ds["month"], ds["pair"])]
            holdout = self._holdout(X, y, keys)

        model = RandomForestClassifier(**self.params).fit(X, y)
        importances = {nome: round(float(w), 5)
                       for nome, w in zip(PROPOSTA_FEATURE_NAMES, model.feature_importances_)}
        metadata: dict[str, Any] = {
            "label": "Crescita volatilita' (modello unico, tabella proposta)",
            "train_months": ds["months"],
            "regimes_in_train": ds["per_regime"],
            "symbols": len(ds["symbols"]),
            "rows": ds["rows"],
            "grow_rate": round(ds["grow_rate"], 4),
            "features": ds["features"],
            "params": {k: v for k, v in self.params.items() if k != "n_jobs"},
            "holdout": holdout,
            "holdout_note": ("diagnostica del modello probe (70/30 cronologico per coppia-mese): "
                             "il modello salvato e' riaddestrato su tutte le righe, holdout compreso"),
            "feature_importances": importances,
        }
        path = self.store.save(MODEL_KEY, model, metadata)
        return {**metadata, "per_pair": ds["per_pair"], "per_regime": ds["per_regime"],
                "months": ds["months"], "symbols_list": ds["symbols"], "path": str(path)}
