"""Addestramento dei 4 modelli Random Forest, uno per regime di mercato.

La classe legge SOLO il set di addestramento (`dataset.training_dataset`): un
mese per regime.  I mesi di validazione non sono indirizzabili da questa classe
(nessun parametro li accetta).  Per ogni regime:

1. costruisce X/y dal mese del regime (tutte le coppie che hanno quel mese);
2. misura una tenuta interna cronologica: primo 70% delle ore di ogni coppia
   per l'addestramento, ultimo 30% per il test (diagnostica, non validazione);
3. riaddestra sui dati interi e salva modello + metadati con ModelStore.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, roc_auc_score

from .dataset import DEFAULT_DATA_DIR, training_dataset
from .features import FAST_PERIOD, SLOW_PERIOD, TIMEFRAME_MINUTES
from .model_store import ModelStore
from .regimes import REGIME_KEYS, regime as get_regime

DEFAULT_PARAMS: dict[str, Any] = {
    "n_estimators": 300,
    "max_depth": 6,
    "min_samples_leaf": 100,
    "max_features": "sqrt",
    "n_jobs": -1,
    "random_state": 42,
}


def _prob_up(model: RandomForestClassifier, X: np.ndarray) -> np.ndarray:
    classes = list(model.classes_)
    if 1 not in classes:
        return np.zeros(len(X))
    return model.predict_proba(X)[:, classes.index(1)]


class RandomForestTrainer:
    """Addestra e salva un RandomForestClassifier per ciascun regime."""

    def __init__(
        self,
        store: ModelStore | None = None,
        params: dict[str, Any] | None = None,
        data_dir: Path | None = None,
        fast_period: int = FAST_PERIOD,
        slow_period: int = SLOW_PERIOD,
        timeframe_minutes: int = TIMEFRAME_MINUTES,
    ):
        self.store = store or ModelStore()
        self.params = {**DEFAULT_PARAMS, **(params or {})}
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.timeframe_minutes = timeframe_minutes

    def _holdout(self, X: np.ndarray, y: np.ndarray, pairs: list[str]) -> dict[str, Any]:
        """Test cronologico interno al mese: ultimo 30% delle ore di ogni coppia."""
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
            "accuracy": float(accuracy_score(y_test, pred)),
            "balanced_accuracy": float(balanced_accuracy_score(y_test, pred)),
            "up_rate": float(np.mean(y_test)),
        }
        if len(set(y_test.tolist())) > 1:
            out["auc"] = float(roc_auc_score(y_test, _prob_up(probe, X[test_idx])))
        return out

    def fit_regime(self, regime_key: str) -> dict[str, Any]:
        ds = training_dataset(
            regime_key,
            data_dir=self.data_dir,
            fast_period=self.fast_period,
            slow_period=self.slow_period,
        )
        X, y, pairs = ds["X"], ds["y"], ds["pair"]
        if len(y) == 0:
            raise ValueError(f"nessuna riga di addestramento per il regime {regime_key} ({ds['month']})")
        if len(set(y.tolist())) < 2:
            raise ValueError(f"etichetta costante per il regime {regime_key}: impossibile addestrare")

        holdout = self._holdout(X, y, pairs)
        model = RandomForestClassifier(**self.params).fit(X, y)
        importances = {
            name: round(float(w), 5) for name, w in zip(ds["features"], model.feature_importances_)
        }
        metadata: dict[str, Any] = {
            "label": ds["label"],
            "train_month": ds["month"],
            "symbols": len(ds["per_pair"]),
            "rows_per_pair": ds["per_pair"],
            "rows": ds["rows"],
            "up_rate": round(ds["up_rate"], 4),
            "features": ds["features"],
            "params": {k: v for k, v in self.params.items() if k != "n_jobs"},
            "timeframe_minutes": self.timeframe_minutes,
            "fast_period": self.fast_period,
            "slow_period": self.slow_period,
            "holdout": holdout,
            "feature_importances": importances,
        }
        path = self.store.save(regime_key, model, metadata)
        return {**metadata, "regime": regime_key, "path": str(path)}

    def fit_all(self, regimes: list[str] | None = None) -> list[dict[str, Any]]:
        keys = list(regimes) if regimes else list(REGIME_KEYS)
        out = []
        for key in keys:
            get_regime(key)  # chiave valida
            out.append(self.fit_regime(key))
        return out
