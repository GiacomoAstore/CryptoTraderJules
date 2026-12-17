"""Collegamento vivo del filtro: close orarie e veto del BUY.

Due porte d'ingresso, stesso nucleo (CloseSeries + compute_features + RandomForestPredictor):

* `LiveMLFilter` — per signal_engine/main.py: una CloseSeries per simbolo,
  `observe()` a ogni tick e `veto()` sul segnale gia' formato.  Il close di
  un'ora e' l'ultimo prezzo visto nel bucket da 60 minuti (lo stesso che usa
  EMACandleStrategy: la barra si chiude al primo tick del bucket nuovo).
* `MLFilteredStrategy` — decoratore di una strategia, per i test offline
  (`run_strategy_trades` chiama solo generate_signal).  Di norma ricava i
  close dai tick; con `bar_closes` usa i close veri delle candele orarie,
  perche' nel backtest i tick sono sintetici e l'ultimo tick di un'ora non e'
  il close.  I SELL passano intatti.
"""
from __future__ import annotations

from collections import deque
from decimal import Decimal
from typing import Any, Sequence

from .features import (
    FAST_PERIOD,
    SLOW_PERIOD,
    TIMEFRAME_MINUTES,
    WINDOW_BARS,
    compute_features,
)
from .predictor import FilterDecision, RandomForestPredictor

Number = Decimal | float | int


class CloseSeries:
    """Serie dei close delle barre da `timeframe_minutes` costruita dai tick."""

    def __init__(self, timeframe_minutes: int = TIMEFRAME_MINUTES, maxlen: int = WINDOW_BARS):
        self.tf_ms = int(timeframe_minutes) * 60_000
        self.closes: deque[float] = deque(maxlen=int(maxlen))
        self._bucket: int | None = None
        self._last: float | None = None

    def update(self, price: Number, ts_ms: int) -> bool:
        """Aggiorna con un tick; True se e' stata chiusa una barra (close aggiunto)."""
        bucket = int(ts_ms) // self.tf_ms
        px = float(price)
        new_bar = self._bucket is None or bucket != self._bucket
        closed = False
        if new_bar and self._bucket is not None and self._last is not None:
            self.closes.append(self._last)
            closed = True
        self._bucket = bucket
        self._last = px
        return closed


class LiveMLFilter:
    """Filtro per il loop del signal engine: serie per simbolo + veto sul BUY."""

    def __init__(
        self,
        predictor: RandomForestPredictor | None = None,
        regime: str | None = None,
        threshold: float = 0.5,
        timeframe_minutes: int = TIMEFRAME_MINUTES,
        fast_period: int = FAST_PERIOD,
        slow_period: int = SLOW_PERIOD,
        window_bars: int = WINDOW_BARS,
    ):
        self.predictor = predictor or RandomForestPredictor()
        self.regime = regime or ""
        self.threshold = float(threshold)
        self.fast_period = fast_period
        self.slow_period = slow_period
        self._series_cfg = {"timeframe_minutes": timeframe_minutes, "maxlen": window_bars}
        self._series: dict[str, CloseSeries] = {}
        self.stats: dict[str, int] = {"checked": 0, "vetoed": 0, "abstain": 0}

    def series(self, symbol: str) -> CloseSeries:
        if symbol not in self._series:
            self._series[symbol] = CloseSeries(**self._series_cfg)
        return self._series[symbol]

    def observe(self, symbol: str, price: Number, ts_ms: int) -> None:
        """Da chiamare a ogni tick, anche senza segnale."""
        self.series(symbol).update(price, ts_ms)

    def veto(self, symbol: str, direction: str, price: Number | None = None,
             ts_ms: int | None = None) -> FilterDecision:
        """Decisione sul segnale; con price/ts aggiorna anche la serie (comodo nei test)."""
        if direction != "BUY":
            return FilterDecision(True, None, "up", "not_buy")
        self.stats["checked"] += 1
        if price is not None and ts_ms is not None:
            self.observe(symbol, price, ts_ms)
        closes = list(self.series(symbol).closes)
        feats = compute_features(closes, self.fast_period, self.slow_period)
        decision = self.predictor.decide(self.regime, "BUY", feats, self.threshold)
        if decision.verdict == "abstain":
            self.stats["abstain"] += 1
        elif not decision.allowed:
            self.stats["vetoed"] += 1
        return decision


class MLFilteredStrategy:
    """Decoratore di strategia: scarta i BUY che il modello del regime da' in ribasso.

    `bar_closes`, se passato, e' l'elenco dei close delle candele orarie del
    periodo (una per barra, in ordine): la serie del filtro si riempie da li'
    invece che dai tick.
    """

    def __init__(
        self,
        inner: Any,
        predictor: RandomForestPredictor | None = None,
        regime: str | None = None,
        threshold: float = 0.5,
        timeframe_minutes: int = TIMEFRAME_MINUTES,
        fast_period: int = FAST_PERIOD,
        slow_period: int = SLOW_PERIOD,
        window_bars: int = WINDOW_BARS,
        bar_closes: Sequence[Number] | None = None,
    ):
        self.inner = inner
        self.name = getattr(inner, "name", inner.__class__.__name__)
        self.regime = regime or ""
        self.threshold = float(threshold)
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.predictor = predictor or RandomForestPredictor()
        self.series = CloseSeries(timeframe_minutes, window_bars)
        self.bar_closes: list[float] | None = (
            [float(c) for c in bar_closes] if bar_closes is not None else None
        )
        self._first_bucket: int | None = None
        self._last_k: int = 0
        self.stats: dict[str, int] = {"signals": 0, "buy": 0, "vetoed": 0, "abstain": 0}

    def _closes(self, tick: dict) -> list[float]:
        if self.bar_closes is None:
            self.series.update(tick["price"], tick["timestamp_ms"])
            return list(self.series.closes)
        bucket = int(tick["timestamp_ms"]) // self.series.tf_ms
        if self._first_bucket is None:
            self._first_bucket = bucket
            first = bucket
        else:
            first = self._first_bucket
        k = max(0, bucket - first)
        if k != self._last_k:
            self._last_k = k
            maxlen = self.series.closes.maxlen
            self.series.closes = deque(self.bar_closes[max(0, k - maxlen):k], maxlen=maxlen)
        return list(self.series.closes)

    def generate_signal(self, tick: dict, context: Any):
        closes = self._closes(tick)
        sig = self.inner.generate_signal(tick, context)
        if sig is None:
            return None
        self.stats["signals"] += 1
        if sig.direction != "BUY":
            return sig
        self.stats["buy"] += 1
        feats = compute_features(closes, self.fast_period, self.slow_period)
        decision = self.predictor.decide(self.regime, "BUY", feats, self.threshold)
        if decision.verdict == "abstain":
            self.stats["abstain"] += 1
        if not decision.allowed:
            self.stats["vetoed"] += 1
            return None
        return sig

    def __getattr__(self, item: str):
        return getattr(self.inner, item)
