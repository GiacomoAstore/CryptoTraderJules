"""Addestramento dei tre Random Forest sul bias di escursione (caso2, caso3, specchio).

Legge SOLO il primo set (4 mesi di addestramento, via
``dataset_escursione.training_dataset_escursione``).  Diagnostica interna
cronologica per ogni caso: per ogni coppia-mese si addestra sul primo 70% delle
ore e si prova sull'ultimo 30% DOPO un embargo di 72 ore (le etichette del train
guardano 72 ore avanti: senza embargo la finestra del train cadrebbe nel test);
poi si riaddestra su tutte le righe e si salva il modello in ``ModelStore``
sotto la chiave ``escursione3g_<caso>``.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, balanced_accuracy_score, roc_auc_score

from .dataset_escursione import (
    CASI,
    ORE_MS,
    ORE_ORIZZONTE,
    training_dataset_escursione,
)
from .escursione import MODEL_KEYS, etichetta_descrizione, soglia_descrizione
from .model_store import ModelStore
from .proposta import PROPOSTA_FEATURE_NAMES
from .trainer import DEFAULT_PARAMS, _prob_up


class EscursioneTrainer:
    """Addestra e salva un RandomForestClassifier per ciascun caso del bias."""

    def __init__(
        self,
        store: ModelStore | None = None,
        params: dict[str, Any] | None = None,
        workers: int = 8,
        symbols: list[str] | None = None,
        dsn: str | None = None,
        casi: tuple[str, ...] = CASI,
        passo_ore: int = 0,
    ):
        self.store = store or ModelStore()
        self.params = {**DEFAULT_PARAMS, **(params or {})}
        self.workers = workers
        self.symbols = symbols
        self.dsn = dsn
        self.casi = tuple(casi)
        #: 0 = tutte le ore; >0 = una riga ogni ``passo_ore`` ore (finestre non sovrapposte)
        passo = int(passo_ore or 0)
        if passo < 0:
            raise ValueError("passo_ore non puo' essere negativo")
        self.passo_ore = passo

    def _holdout(
        self,
        X: np.ndarray,
        y: np.ndarray,
        keys: list[str],
        ts: list[int],
        embargo_ore: float | None = None,
    ) -> dict[str, Any]:
        """Test cronologico interno con embargo: ultimo 30% delle ore, dopo un vuoto.

        Le etichette del train guardano ``ORE_ORIZZONTE`` ore avanti: senza
        embargo le finestre delle ultime righe di train cadrebbero nel test e
        l'AUC in campione si gonfierebbe.  Si taglia al 70%, si butta tutto
        cio' che nei ``embargo_ore`` successivi (default = orizzonte) e si prova
        sull'ultimo blocco rimasto.  Le righe si riordinano per timestamp, cosi'
        non dipende dall'ordine di arrivo dei processi.
        """
        embargo_ms = int((ORE_ORIZZONTE if embargo_ore is None else embargo_ore) * ORE_MS)
        train_idx: list[int] = []
        test_idx: list[int] = []
        for key in sorted(set(keys)):
            idx = sorted((i for i, k in enumerate(keys) if k == key), key=lambda i: ts[i])
            cut = int(len(idx) * 0.7)
            if cut == 0 or cut == len(idx):
                continue
            lim = ts[idx[cut - 1]] + embargo_ms
            train_idx.extend(idx[:cut])
            test_idx.extend(i for i in idx[cut:] if ts[i] > lim)
        if not train_idx or not test_idx:
            return {"rows": 0}
        probe = RandomForestClassifier(**self.params).fit(X[train_idx], y[train_idx])
        pred = probe.predict(X[test_idx])
        y_test = y[test_idx]
        out: dict[str, Any] = {
            "rows": int(len(test_idx)),
            "rows_train": int(len(train_idx)),
            "embargo_ore": (ORE_ORIZZONTE if embargo_ore is None else embargo_ore),
            "in_sample": True,
            "accuracy": round(float(accuracy_score(y_test, pred)), 4),
            "balanced_accuracy": round(float(balanced_accuracy_score(y_test, pred)), 4),
            "base_rate": round(float(np.mean(y_test)), 4),
        }
        if len(set(y_test.tolist())) > 1:
            out["auc"] = round(float(roc_auc_score(y_test, _prob_up(probe, X[test_idx]))), 4)
        return out

    def fit(self, evaluate_holdout: bool = True) -> dict[str, Any]:
        ds = training_dataset_escursione(symbols=self.symbols, workers=self.workers, dsn=self.dsn,
                                         passo_ore=self.passo_ore)
        X = ds["X"]
        if ds["rows"] == 0:
            raise ValueError("nessuna riga di addestramento: controllare DB e simboli")
        keys = [f"{m}:{p}" for m, p in zip(ds["month"], ds["pair"])]

        out: dict[str, Any] = {
            "rows": ds["rows"], "features": ds["features"],
            "orizzonte_ore": ORE_ORIZZONTE,
            "per_pair": ds["per_pair"], "months": ds["months"],
            "symbols": ds["symbols"], "rates": ds["rates"], "casi": {},
        }
        for caso in self.casi:
            y = ds["y"][caso]
            if len(set(y.tolist())) < 2:
                raise ValueError(f"etichetta costante per {caso}: impossibile addestrare")
            holdout: dict[str, Any] = {"rows": 0}
            if evaluate_holdout:
                holdout = self._holdout(X, y, keys, ds["ts"])
            model = RandomForestClassifier(**self.params).fit(X, y)
            importances = {nome: round(float(w), 5)
                           for nome, w in zip(PROPOSTA_FEATURE_NAMES, model.feature_importances_)}
            metadata: dict[str, Any] = {
                "label": etichetta_descrizione(caso),
                "caso": caso,
                "soglia": soglia_descrizione(caso),
                "features_n": len(ds["features"]),
                "orizzonte_ore": ORE_ORIZZONTE,
                "passo_ore": self.passo_ore,
                "train_months": ds["months"],
                "symbols": len(ds["symbols"]),
                "rows": ds["rows"],
                "base_rate": round(ds["rates"][caso], 4),
                "features": ds["features"],
                "params": {k: v for k, v in self.params.items() if k != "n_jobs"},
                "holdout": holdout,
                "holdout_note": (
                    "holdout non calcolabile: nessuna riga di test dopo l'embargo "
                    "(passo troppo grande o mesi troppo corti)"
                    if not holdout.get("rows")
                    else ("diagnostica del modello probe (70/30 cronologico per coppia-mese, "
                          f"embargo {ORE_ORIZZONTE}h tra train e test): il modello salvato e' "
                          "riaddestrato su tutte le righe, holdout compreso"
                          + (f"; righe a passo {self.passo_ore}h (finestre non sovrapposte)"
                             if self.passo_ore else ""))),
                "feature_importances": importances,
            }
            path = self.store.save(MODEL_KEYS[caso], model, metadata)
            top = sorted(importances.items(), key=lambda kv: -kv[1])[:5]
            out["casi"][caso] = {**metadata, "path": str(path),
                                 "top_features": [{"nome": k, "peso": v} for k, v in top]}
        return out
