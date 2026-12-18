"""Filtro Random Forest a MODELLO UNICO sulla VOLATILITA' dell'ora successiva.

Un solo ``RandomForestClassifier`` per tutti i 4 mesi di addestramento (come la
variante "modello unico"), con le 36 colonne della tabella proposta: le 9
funzioni x 4 orizzonti (1h, 4h, 1d, 3d).  Le 4 colonne ``regime_*`` sono state
tolte il 18/12/2026 (restano solo nelle righe prodotte con ``regime=...`` per i
modelli salvati prima).

L'etichetta NON e' la direzione ma la CRESCITA della volatilita' realizzata:
1 se la volatilita' dell'ora che comincia alla chiusura della candela oraria
(t1 = ts + 60 min) e' maggiore di quella dell'ora precedente, altrimenti 0.

Regola d'ingresso: un BUY passa solo se P(volatilita' in crescita) >= soglia
(0,5 di default); i SELL passano sempre; senza feature il filtro si astiene e
lascia passare il segnale.
"""
from __future__ import annotations

from typing import Any

from .model_store import ModelStore
from .predictor import FilterDecision
from .proposta import ORA_MS, PROPOSTA_FEATURE_NAMES

#: chiave del modello in ``ModelStore`` (non sovrascrive i modelli precedenti)
MODEL_KEY = "volatilita_single"
#: colonne in ingresso = le 36 (senza regime) della tabella proposta
VOLATILITA_FEATURE_NAMES: tuple[str, ...] = PROPOSTA_FEATURE_NAMES


class VolatilitaPredictor:
    """Un solo modello (chiave ``volatilita_single``), sola inferenza."""

    def __init__(self, store: ModelStore | None = None):
        self.store = store or ModelStore()
        self._loaded: tuple[Any, dict[str, Any]] | None = None

    def model(self) -> tuple[Any, dict[str, Any]]:
        if self._loaded is None:
            self._loaded = self.store.load(MODEL_KEY)
        return self._loaded

    def prob_grow(self, features: dict[str, float]) -> float:
        """Probabilita' che la volatilita' dell'ora successiva sia in crescita."""
        model, meta = self.model()
        cols = meta.get("features") or list(VOLATILITA_FEATURE_NAMES)
        row = [[float(features[c]) for c in cols]]
        proba = model.predict_proba(row)[0]
        classes = list(model.classes_)
        return float(proba[classes.index(1)]) if 1 in classes else 0.0

    def decide(
        self,
        direction: str,
        features: dict[str, float] | None,
        threshold: float = 0.5,
    ) -> FilterDecision:
        """BUY ammesso se P(crescita volatilita') >= soglia; SELL passa sempre."""
        if direction != "BUY":
            return FilterDecision(True, None, "up", "not_buy")
        if features is None:
            return FilterDecision(True, None, "abstain", "no_features")
        p = self.prob_grow(features)
        if p < float(threshold):
            return FilterDecision(False, p, "not_growing", "vol_not_growing")
        return FilterDecision(True, p, "growing", "vol_growing")


class VolatilitaFilteredStrategy:
    """Decoratore di strategia: lascia passare il BUY solo se la volatilita' sale.

    ``features_by_ts`` e' ``{ts: riga}`` sulle candele orarie chiuse (ts = inizio
    della barra), come restituito da ``MarketDataRepository.caratteristiche_proposta``.
    Al tick della barra k (in corso) l'ultima candela chiusa e' k-1.
    """

    def __init__(
        self,
        inner: Any,
        features_by_ts: dict[int, dict[str, float]],
        predictor: VolatilitaPredictor | None = None,
        threshold: float = 0.5,
        timeframe_minutes: int = 60,
    ):
        self.inner = inner
        self.name = getattr(inner, "name", inner.__class__.__name__)
        self.threshold = float(threshold)
        self.predictor = predictor or VolatilitaPredictor()
        self.tf_ms = int(timeframe_minutes) * 60_000
        # le righe di feature sono orarie (ts = inizio dell'ora chiusa): la chiave e'
        # sempre l'ora, cosi' anche con tf=15 si usa l'ultima ora chiusa e non un
        # bucket intermedio in cui le feature non esistono (prima -> abstain -> passa)
        self._by_hour: dict[int, dict[str, float]] = {
            int(ts) // ORA_MS: riga for ts, riga in features_by_ts.items()
        }
        self.stats: dict[str, int] = {"signals": 0, "buy": 0, "vetoed": 0, "abstain": 0}

    def generate_signal(self, tick: dict, context: Any):
        sig = self.inner.generate_signal(tick, context)
        if sig is None:
            return None
        self.stats["signals"] += 1
        if sig.direction != "BUY":
            return sig
        self.stats["buy"] += 1
        ora = int(tick["timestamp_ms"]) // ORA_MS
        feats = self._by_hour.get(ora - 1)
        decision = self.predictor.decide("BUY", feats, self.threshold)
        if decision.verdict == "abstain":
            self.stats["abstain"] += 1
        if not decision.allowed:
            self.stats["vetoed"] += 1
            return None
        return sig

    def __getattr__(self, item: str):
        return getattr(self.inner, item)
