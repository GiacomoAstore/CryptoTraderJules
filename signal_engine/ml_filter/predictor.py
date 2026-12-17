"""Inferenza del filtro Random Forest: decide se lasciare passare un BUY.

Nessun codice di addestramento e nessun accesso ai dati storici: la classe
carica un modello per regime con ModelStore e valuta le feature correnti.

Regola: i segnali SELL passano sempre; un BUY viene fermato quando il modello
del regime dice «prossima ora in ribasso», cioe' P(rialzo) < soglia (default
0.5).  Senza regime configurato o senza storia sufficiente il filtro si
astiene e lascia passare il segnale.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .features import FEATURE_NAMES
from .model_store import ModelStore


@dataclass(frozen=True)
class FilterDecision:
    allowed: bool
    prob_up: float | None
    verdict: str  # "up" | "down" | "abstain"
    reason: str


class RandomForestPredictor:
    """Carica i modelli per regime (una volta) e risponde sulle feature correnti."""

    def __init__(self, store: ModelStore | None = None):
        self.store = store or ModelStore()
        self._cache: dict[str, tuple[Any, dict[str, Any]]] = {}

    def model(self, regime: str) -> tuple[Any, dict[str, Any]]:
        if regime not in self._cache:
            self._cache[regime] = self.store.load(regime)
        return self._cache[regime]

    def prob_up(self, regime: str, features: dict[str, float]) -> float:
        """Probabilita' che la prossima ora chiuda in rialzo."""
        model, meta = self.model(regime)
        cols = meta.get("features") or list(FEATURE_NAMES)
        row = [[float(features[c]) for c in cols]]
        proba = model.predict_proba(row)[0]
        classes = list(model.classes_)
        return float(proba[classes.index(1)]) if 1 in classes else 0.0

    def decide(
        self,
        regime: str | None,
        direction: str,
        features: dict[str, float] | None,
        threshold: float = 0.5,
    ) -> FilterDecision:
        if direction != "BUY":
            return FilterDecision(True, None, "up", "not_buy")
        if not regime:
            return FilterDecision(True, None, "abstain", "no_regime")
        if features is None:
            return FilterDecision(True, None, "abstain", "no_features")
        p = self.prob_up(regime, features)
        if p < float(threshold):
            return FilterDecision(False, p, "down", "rf_down")
        return FilterDecision(True, p, "up", "rf_up")
