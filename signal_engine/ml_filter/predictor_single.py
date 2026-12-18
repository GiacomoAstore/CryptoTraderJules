"""Inferenza del Random Forest unico: un solo modello, regime dentro le feature.

Come `RandomForestPredictor` (SELL passano sempre, BUY fermato se P(rialzo) <
soglia), ma il modello e' uno solo (chiave "single") e riceve anche il regime
scelto a mano: `features` deve contenere `regime_<chiave>` a 1 per il regime.
"""
from __future__ import annotations

from typing import Any

from .features_single import SINGLE_FEATURE_NAMES
from .model_store import ModelStore
from .predictor import FilterDecision
from .trainer_single import SINGLE_MODEL_KEY


class SingleModelPredictor:
    """Carica il modello unico (una volta) e risponde sulle feature correnti."""

    def __init__(self, store: ModelStore | None = None):
        self.store = store or ModelStore()
        self._loaded: tuple[Any, dict[str, Any]] | None = None

    def model(self) -> tuple[Any, dict[str, Any]]:
        if self._loaded is None:
            self._loaded = self.store.load(SINGLE_MODEL_KEY)
        return self._loaded

    def prob_up(self, features: dict[str, float]) -> float:
        model, meta = self.model()
        cols = meta.get("features") or list(SINGLE_FEATURE_NAMES)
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
        p = self.prob_up(features)
        if p < float(threshold):
            return FilterDecision(False, p, "down", "rf_down")
        return FilterDecision(True, p, "up", "rf_up")
