"""Feature del filtro Random Forest (medie mobili e tendenza, candele 60m).

Le feature si calcolano sui CLOSE delle candele da 60 minuti di una coppia —
lo stesso orizzonte del segnale B-60m (EMA 5/13 su close orarie).  Descrivono
la media corta, la media lunga e la tendenza che esprimono:

    ema_fast_bps        (close - EMA_fast) / close * 10000
    ema_slow_bps        (close - EMA_slow) / close * 10000
    sep_bps             (EMA_fast - EMA_slow) / close * 10000   (con segno)
    trend               1.0 se EMA_fast > EMA_slow, altrimenti 0.0
    ema_fast_slope_bps  (EMA_fast[t] - EMA_fast[t-1]) / close * 10000
    ema_slow_slope_bps  (EMA_slow[t] - EMA_slow[t-1]) / close * 10000

`feature_rows` restituisce una riga per ogni barra t a partire da
`slow_period`: la EMA a t usa solo i close 0..t (nessun dato futuro) e a t-1
esiste per la pendenza.  L'etichetta non si calcola qui: e' rialzo se
close[t+1] > close[t] (la direzione della prossima ora).
"""
from __future__ import annotations

from typing import Sequence

FAST_PERIOD = 5
SLOW_PERIOD = 13
TIMEFRAME_MINUTES = 60
# Close tenute dalla serie viva: la memoria dell'EMA e' ~2*slow_period,
# 240 barre (10 giorni di ore) rendono trascurabile la differenza di semina.
WINDOW_BARS = 240

FEATURE_NAMES: tuple[str, ...] = (
    "ema_fast_bps",
    "ema_slow_bps",
    "sep_bps",
    "trend",
    "ema_fast_slope_bps",
    "ema_slow_slope_bps",
)

_BPS = 10_000.0


def ema_series(values: Sequence[float], period: int) -> list[float | None]:
    """EMA seminata con la media delle prime `period`; None prima di periodo-1."""
    out: list[float | None] = [None] * len(values)
    if period <= 0 or len(values) < period:
        return out
    k = 2.0 / (period + 1)
    prev = sum(values[:period]) / period
    out[period - 1] = prev
    for i in range(period, len(values)):
        prev = (values[i] - prev) * k + prev
        out[i] = prev
    return out


def feature_rows(
    closes: Sequence[float],
    fast_period: int = FAST_PERIOD,
    slow_period: int = SLOW_PERIOD,
) -> tuple[list[int], list[dict[str, float]]]:
    """(indici, righe): feature della barra t per t in [slow_period, len-1]."""
    fast = ema_series(closes, fast_period)
    slow = ema_series(closes, slow_period)
    start = max(int(fast_period), int(slow_period))
    indices: list[int] = []
    rows: list[dict[str, float]] = []
    for t in range(start, len(closes)):
        c = float(closes[t])
        f, s = fast[t], slow[t]
        pf, ps = fast[t - 1], slow[t - 1]
        if c <= 0 or f is None or s is None or pf is None or ps is None:
            continue
        inv = _BPS / c
        indices.append(t)
        rows.append({
            "ema_fast_bps": (c - f) * inv,
            "ema_slow_bps": (c - s) * inv,
            "sep_bps": (f - s) * inv,
            "trend": 1.0 if f > s else 0.0,
            "ema_fast_slope_bps": (f - pf) * inv,
            "ema_slow_slope_bps": (s - ps) * inv,
        })
    return indices, rows


def compute_features(
    closes: Sequence[float],
    fast_period: int = FAST_PERIOD,
    slow_period: int = SLOW_PERIOD,
) -> dict[str, float] | None:
    """Feature dell'ultima barra chiusa, None se la serie e' troppo corta."""
    _, rows = feature_rows(closes, fast_period, slow_period)
    return rows[-1] if rows else None
