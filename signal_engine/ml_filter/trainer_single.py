"""Addestramento del Random Forest UNICO (un solo modello per tutti i regimi).

Legge SOLO il primo set (4 mesi di addestramento, via `single_training_dataset`).
Diagnostica interna cronologica: per ogni coppia-mese si addestra sul primo 70%
delle ore e si prova sull'ultimo 30%; poi si riaddestra su tutte le righe e si
salva il modello con ModelStore sotto la chiave "single".
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, roc_auc_score

from .dataset import DEFAULT_DATA_DIR
from .dataset_single import single_training_dataset
from .features import FAST_PERIOD, SLOW_PERIOD, TIMEFRAME_MINUTES
from .model_store import ModelStore
from .trainer import DEFAULT_PARAMS, _prob_up

SINGLE_MODEL_KEY = "single"


class SingleRandomForestTrainer:
    """Addestra e salva l'unico RandomForestClassifier (tutti i regimi in feature)."""

    def __init__(
        self,
        store: ModelStore | None = None,
        params: dict[str, Any] | None = None,
        data_dir: Path | None = None,
        fast_period: int = FAST_PERIOD,
        slow_period: int = SLOW_PERIOD,
        timeframe_minutes: int = TIMEFRAME_MINUTES,
        days: int | None = None,
        workers: int = 8,
    ):
        self.store = store or ModelStore()
        self.params = {**DEFAULT_PARAMS, **(params or {})}
        self.data_dir = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.timeframe_minutes = timeframe_minutes
        self.days = days
        self.workers = workers

    def _holdout(self, X: np.ndarray, y: np.ndarray, keys: list[str]) -> dict[str, Any]:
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
            "accuracy": float(accuracy_score(y_test, pred)),
            "balanced_accuracy": float(balanced_accuracy_score(y_test, pred)),
            "up_rate": float(np.mean(y_test)),
        }
        if len(set(y_test.tolist())) > 1:
            out["auc"] = float(roc_auc_score(y_test, _prob_up(probe, X[test_idx])))
        return out

    def fit(self, evaluate_holdout: bool = True) -> dict[str, Any]:
        ds = single_training_dataset(
            data_dir=self.data_dir,
            fast_period=self.fast_period,
            slow_period=self.slow_period,
            days=self.days,
            workers=self.workers,
        )
        X, y = ds["X"], ds["y"]
        if len(y) == 0:
            raise ValueError("nessuna riga di addestramento")
        if len(set(y.tolist())) < 2:
            raise ValueError("etichetta costante: impossibile addestrare")

        holdout: dict[str, Any] = {"rows": 0}
        if evaluate_holdout:
            holdout = self._holdout(X, y, [f"{m}:{p}" for m, p in zip(ds["month"], ds["pair"])])

        model = RandomForestClassifier(**self.params).fit(X, y)
        importances = {
            name: round(float(w), 5) for name, w in zip(ds["features"], model.feature_importances_)
        }
        metadata: dict[str, Any] = {
            "label": "Unico (tutti i regimi)",
            "train_months": ds["months"],
            "regimes_in_train": ds["per_regime"],
            "symbols": len(ds["symbols"]),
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
        path = self.store.save(SINGLE_MODEL_KEY, model, metadata)
        return {**metadata, "path": str(path)}
