"""Filtro Random Forest per regime di mercato sul segnale di acquisto.

  features.py    feature dalle medie (corta, lunga, pendenza, tendenza) su candele 60m
  regimes.py     i 4 regimi e la mappa mese -> regime, con isolamento dei due set
  dataset.py     set di addestramento (solo primo set: un mese per regime)
  trainer.py     RandomForestTrainer: addestra e salva un modello per regime
  model_store.py ModelStore: salvataggio e caricamento (<regime>.joblib + .json)
  predictor.py   RandomForestPredictor: sola inferenza, veto del BUY in ribasso
  live.py        CloseSeries, LiveMLFilter (signal engine), MLFilteredStrategy (test)
"""
from .features import FEATURE_NAMES, compute_features, feature_rows
from .live import CloseSeries, LiveMLFilter, MLFilteredStrategy
from .model_store import ModelStore
from .predictor import FilterDecision, RandomForestPredictor
from .regimes import (
    REGIME_KEYS,
    REGIMES,
    TRAIN_MONTHS,
    VALIDATION_MONTHS,
    Regime,
    regime,
    regime_for_train_month,
    regime_for_validation_month,
)

__all__ = [
    "CloseSeries",
    "FEATURE_NAMES",
    "FilterDecision",
    "LiveMLFilter",
    "MLFilteredStrategy",
    "ModelStore",
    "REGIMES",
    "REGIME_KEYS",
    "RandomForestPredictor",
    "Regime",
    "TRAIN_MONTHS",
    "VALIDATION_MONTHS",
    "compute_features",
    "feature_rows",
    "regime",
    "regime_for_train_month",
    "regime_for_validation_month",
]
