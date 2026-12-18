"""Collegamento offline del Random Forest unico: decoratore di strategia.

`SingleFilteredStrategy` avvolge una strategia (es. EMACandleStrategy 60m) e
scarta i BUY se il modello unico da' P(rialzo prossima ora) < soglia.  Riceve
le stesse barre orarie del backtest: al primo tick della barra k (barra in
corso) l'ultima barra chiusa e' k-1, e le feature si calcolano su bars[:k]
(nessun dato futuro).  I SELL passano intatti.
"""
from __future__ import annotations

from typing import Any, Sequence

from .features_single import single_feature_at
from .predictor_single import SingleModelPredictor

TIMEFRAME_MS = 60 * 60 * 1000


class SingleFilteredStrategy:
    """Decoratore di strategia con il modello RF unico (un modello per tutto)."""

    def __init__(
        self,
        inner: Any,
        bars: Sequence[dict],
        regime: str | None,
        predictor: SingleModelPredictor | None = None,
        threshold: float = 0.5,
        timeframe_minutes: int = 60,
    ):
        self.inner = inner
        self.name = getattr(inner, "name", inner.__class__.__name__)
        self.bars = list(bars)
        self.regime = regime or ""
        self.threshold = float(threshold)
        self.predictor = predictor or SingleModelPredictor()
        self.tf_ms = int(timeframe_minutes) * 60_000
        self._bucket_to_idx = {int(b["ts"]) // self.tf_ms: i for i, b in enumerate(self.bars)}
        self._cache: dict[int, dict[str, float] | None] = {}
        self.stats: dict[str, int] = {"signals": 0, "buy": 0, "vetoed": 0, "abstain": 0}

    def _features_for_bucket(self, ts_ms: int) -> dict[str, float] | None:
        idx = self._bucket_to_idx.get(int(ts_ms) // self.tf_ms)
        if idx is None or idx == 0:
            return None
        t = idx - 1  # ultima barra chiusa
        if t not in self._cache:
            self._cache[t] = single_feature_at(self.bars, t, self.regime) if self.regime else None
        return self._cache[t]

    def generate_signal(self, tick: dict, context: Any):
        sig = self.inner.generate_signal(tick, context)
        if sig is None:
            return None
        self.stats["signals"] += 1
        if sig.direction != "BUY":
            return sig
        self.stats["buy"] += 1
        feats = self._features_for_bucket(int(tick["timestamp_ms"]))
        decision = self.predictor.decide(self.regime, "BUY", feats, self.threshold)
        if decision.verdict == "abstain":
            self.stats["abstain"] += 1
        if not decision.allowed:
            self.stats["vetoed"] += 1
            return None
        return sig

    def __getattr__(self, item: str):
        return getattr(self.inner, item)
