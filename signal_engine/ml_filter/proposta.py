"""Filtro Random Forest "tabella proposta": quattro modelli, uno per regime.

Come il primo filtro per regime (un modello di ``RandomForestClassifier`` per
ciascuno dei 4 regimi di mercato, ``regimes.REGIME_KEYS``), ma le colonne in
ingresso sono le 36 della **tabella proposta** dalla ricerca multi-orizzonte
(9 funzioni x 4 orizzonti: 1h, 4h, 1d, 3d), lette dal DB ``finance_mysql`` con
``MarketDataRepository.caratteristiche_proposta``.  Le 4 colonne uno-a-uno del
regime (``regime_<chiave>``) sono state tolte il 18/12/2026: non fanno piu'
parte di ``PROPOSTA_FEATURE_NAMES`` (36 colonne), restano solo nelle righe
prodotte con ``regime=...`` per i modelli salvati prima (``proposta_<regime>``).

Ogni modello sta in ``ModelStore`` sotto la chiave ``proposta_<regime>``: non
sovrascrive i modelli ``<regime>`` del primo esperimento.
"""
from __future__ import annotations

from typing import Any, Sequence

from .model_store import ModelStore
from .predictor import FilterDecision
from .regimes import REGIME_KEYS

#: etichette degli orizzonti, nell'ordine in cui compaiono le colonne
ORIZZONTI_TAG: tuple[str, ...] = ("1h", "4h", "1d", "3d")
#: le nove funzioni della tabella proposta (stesse per ogni orizzonte)
COLONNE_PROPOSTA: tuple[str, ...] = ("bb_pos", "bb_width_pct", "rsi_14", "stoch_k", "stoch_d",
                                     "adx_14", "ema_diff_pct", "trend", "ret_1")
#: durata di una candela oraria (ms)
ORA_MS = 3_600_000


def proposta_feature_names() -> tuple[str, ...]:
    """Le 36 colonne multi-orizzonte (9 funzioni x 4 orizzonti).

    Le 4 colonne ``regime_<chiave>`` sono state tolte (18/12/2026): erano un
    one-hot del mese scelto a mano, cioe' un'informazione ex-post che nel vivo
    non esiste.  ``MarketDataRepository.caratteristiche_proposta(regime=...)``
    continua a produrle se chiamato con un regime (servono ai modelli
    ``proposta_<regime>`` e ``volatilita_single`` salvati prima), ma non fanno
    piu' parte delle colonne in ingresso dei modelli nuovi.
    """
    return tuple(f"{c}_{t}" for t in ORIZZONTI_TAG for c in COLONNE_PROPOSTA)


PROPOSTA_FEATURE_NAMES: tuple[str, ...] = proposta_feature_names()


def model_key(regime: str) -> str:
    """Chiave del modello di un regime in ``ModelStore``."""
    if regime not in REGIME_KEYS:
        raise KeyError(f"regime sconosciuto '{regime}'. Validi: {list(REGIME_KEYS)}")
    return f"proposta_{regime}"


class PropostaPredictor:
    """I 4 modelli per regime (chiave ``proposta_<regime>``), sola inferenza."""

    def __init__(self, store: ModelStore | None = None):
        self.store = store or ModelStore()
        self._loaded: dict[str, tuple[Any, dict[str, Any]]] = {}

    def model(self, regime: str) -> tuple[Any, dict[str, Any]]:
        key = model_key(regime)
        if key not in self._loaded:
            self._loaded[key] = self.store.load(key)
        return self._loaded[key]

    def prob_up(self, regime: str, features: dict[str, float]) -> float:
        model, meta = self.model(regime)
        cols = meta.get("features") or list(PROPOSTA_FEATURE_NAMES)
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
        """BUY vetato se P(rialzo prossima ora) < soglia; SELL e astensioni passano."""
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


class PropostaFilteredStrategy:
    """Decoratore di strategia: veto sui BUY con le feature della tabella proposta.

    ``features_by_ts`` e' ``{ts: riga}`` sulle candele orarie chiuse (ts = inizio
    della barra), com'e' restituito da ``MarketDataRepository.caratteristiche_proposta``.
    Al tick della barra k (in corso) l'ultima candela chiusa e' k-1, quindi si
    guarda la riga di bucket ``k-1``: nessun dato della barra in corso.
    """

    def __init__(
        self,
        inner: Any,
        features_by_ts: dict[int, dict[str, float]],
        regime: str | None,
        predictor: PropostaPredictor | None = None,
        threshold: float = 0.5,
        timeframe_minutes: int = 60,
    ):
        self.inner = inner
        self.name = getattr(inner, "name", inner.__class__.__name__)
        self.regime = regime or ""
        self.threshold = float(threshold)
        self.predictor = predictor or PropostaPredictor()
        self.tf_ms = int(timeframe_minutes) * 60_000
        # le righe di feature sono orarie (ts = inizio dell'ora chiusa): la chiave e'
        # sempre l'ora, cosi' anche con tf=15 si usa l'ultima ora chiusa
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
        decision = self.predictor.decide(self.regime, "BUY", feats, self.threshold)
        if decision.verdict == "abstain":
            self.stats["abstain"] += 1
        if not decision.allowed:
            self.stats["vetoed"] += 1
            return None
        return sig

    def __getattr__(self, item: str):
        return getattr(self.inner, item)


def matrix(rows: Sequence[dict[str, float]], features: Sequence[str] = PROPOSTA_FEATURE_NAMES):
    """Matrice numpy (float32) delle righe, nell'ordine delle colonne richieste."""
    import numpy as np

    return np.asarray([[float(r[c]) for c in features] for r in rows], dtype=np.float32).reshape(
        -1, len(features)
    )
