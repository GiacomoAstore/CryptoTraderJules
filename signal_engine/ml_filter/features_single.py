"""Feature del modello Random Forest UNICO (tutti i regimi insieme).

Un solo modello per tutti i mesi: riceve le proprieta' complete della barra
oraria appena chiusa (prezzo, volume, orario) piu' il regime di mercato come
colonna (indicato a mano: uno dei 4 di `regimes.REGIME_KEYS`).

Ogni riga descrive la barra t (candela 60m chiusa) e usa SOLO barre 0..t:

    ema_fast_bps, ema_slow_bps, sep_bps, trend,
    ema_fast_slope_bps, ema_slow_slope_bps     (le 6 feature del filtro per regime)
    ret_1h_bps, ret_3h_bps, ret_24h_bps       (ritorni sul close)
    vol_24h_bps                               (deviazione standard dei 24 ritorni orari)
    range_1h_bps, body_bps                    (ampiezza massima e corpo della barra)
    wick_up_bps, wick_down_bps                (ombre superiori/inferiori)
    close_pos                                 ((close - low) / (high - low), 0..1)
    volume_ratio_24                           (volume t / media volume delle 24 ore prima)
    volume_z24                                (scarto del volume dalla media in dev. std)
    rsi_14                                    (RSI su 14 variazioni orarie)
    atr_14_bps                                (media dei range delle ultime 14 barre)
    pos_in_range_24                           (dove sta il close nel range di 24 ore)
    hour_sin, hour_cos                        (ora UTC, codifica ciclica)
    dow_sin, dow_cos                          (giorno della settimana UTC, ciclica)
    regime_<chiave>                           (una colonna 0/1 per ciascuno dei 4 regimi)
"""
from __future__ import annotations

import math
from typing import Sequence

from .features import FAST_PERIOD, SLOW_PERIOD, ema_series
from .regimes import REGIME_KEYS

BPS = 10_000.0
LOOKBACK = 24  # barre orarie per ritorni, volatilita', volume medio e range


def single_feature_names() -> tuple[str, ...]:
    return (
        "ema_fast_bps", "ema_slow_bps", "sep_bps", "trend",
        "ema_fast_slope_bps", "ema_slow_slope_bps",
        "ret_1h_bps", "ret_3h_bps", "ret_24h_bps", "vol_24h_bps",
        "range_1h_bps", "body_bps", "wick_up_bps", "wick_down_bps", "close_pos",
        "volume_ratio_24", "volume_z24", "rsi_14", "atr_14_bps", "pos_in_range_24",
        "hour_sin", "hour_cos", "dow_sin", "dow_cos",
        *(f"regime_{k}" for k in REGIME_KEYS),
    )


SINGLE_FEATURE_NAMES: tuple[str, ...] = single_feature_names()


def _rsi(closes: Sequence[float], t: int, period: int = 14) -> float:
    gains = 0.0
    losses = 0.0
    for j in range(t - period + 1, t + 1):
        d = closes[j] - closes[j - 1]
        if d >= 0:
            gains += d
        else:
            losses -= d
    if gains + losses <= 0:
        return 50.0
    rs = gains / losses if losses > 0 else float("inf")
    return 100.0 - 100.0 / (1.0 + rs)


def _bar_row(bars: Sequence[dict], t: int, closes: Sequence[float],
             fast: Sequence[float | None], slow: Sequence[float | None]) -> dict[str, float]:
    c = float(closes[t])
    b = bars[t]
    o, h, l, v = float(b["open"]), float(b["high"]), float(b["low"]), float(b["volume"])
    inv = BPS / c

    def ret(k: int) -> float:
        return (c - float(closes[t - k])) / float(closes[t - k]) * BPS

    rets = [(float(closes[j]) - float(closes[j - 1])) / float(closes[j - 1]) for j in range(t - LOOKBACK + 1, t + 1)]
    mean_r = sum(rets) / len(rets)
    vol = math.sqrt(sum((r - mean_r) ** 2 for r in rets) / len(rets)) * BPS

    vols = [float(bars[j]["volume"]) for j in range(t - LOOKBACK, t)]
    mean_v = sum(vols) / len(vols)
    var_v = sum((x - mean_v) ** 2 for x in vols) / len(vols)
    std_v = math.sqrt(var_v)
    volume = float(b["volume"])

    atr = sum(float(bars[j]["high"]) - float(bars[j]["low"]) for j in range(t - 13, t + 1)) / 14.0
    lows = [float(bars[j]["low"]) for j in range(t - LOOKBACK + 1, t + 1)]
    highs = [float(bars[j]["high"]) for j in range(t - LOOKBACK + 1, t + 1)]
    lo24, hi24 = min(lows), max(highs)

    ts_ms = int(b["ts"])
    hour = (ts_ms // 3_600_000) % 24
    dow = ((ts_ms // 86_400_000) + 3) % 7  # 1970-01-01 era giovedi' (3)
    return {
        "ema_fast_bps": (c - float(fast[t])) * inv,
        "ema_slow_bps": (c - float(slow[t])) * inv,
        "sep_bps": (float(fast[t]) - float(slow[t])) * inv,
        "trend": 1.0 if float(fast[t]) > float(slow[t]) else 0.0,
        "ema_fast_slope_bps": (float(fast[t]) - float(fast[t - 1])) * inv,
        "ema_slow_slope_bps": (float(slow[t]) - float(slow[t - 1])) * inv,
        "ret_1h_bps": ret(1),
        "ret_3h_bps": ret(3),
        "ret_24h_bps": ret(LOOKBACK),
        "vol_24h_bps": vol,
        "range_1h_bps": (h - l) * inv,
        "body_bps": (c - o) / o * BPS,
        "wick_up_bps": (h - max(o, c)) * inv,
        "wick_down_bps": (min(o, c) - l) * inv,
        "close_pos": (c - l) / (h - l) if h > l else 0.5,
        "volume_ratio_24": volume / mean_v if mean_v > 0 else 1.0,
        "volume_z24": (volume - mean_v) / std_v if std_v > 0 else 0.0,
        "rsi_14": _rsi(closes, t, 14),
        "atr_14_bps": atr * inv,
        "pos_in_range_24": (c - lo24) / (hi24 - lo24) if hi24 > lo24 else 0.5,
        "hour_sin": math.sin(2 * math.pi * hour / 24.0),
        "hour_cos": math.cos(2 * math.pi * hour / 24.0),
        "dow_sin": math.sin(2 * math.pi * dow / 7.0),
        "dow_cos": math.cos(2 * math.pi * dow / 7.0),
    }


def single_feature_rows(
    bars: Sequence[dict],
    regime_key: str,
    fast_period: int = FAST_PERIOD,
    slow_period: int = SLOW_PERIOD,
) -> tuple[list[int], list[dict[str, float]]]:
    """(indici t, righe) per t da max(lookback, slow) a len(bars)-1.

    Una riga per barra chiusa t: serve almeno 1 barra dopo (t+1) per
    l'etichetta; chi chiama scarta l'ultimo indice se manca.
    """
    if regime_key not in REGIME_KEYS:
        raise KeyError(f"regime sconosciuto '{regime_key}'. Validi: {list(REGIME_KEYS)}")
    closes = [float(b["close"]) for b in bars]
    fast = ema_series(closes, fast_period)
    slow = ema_series(closes, slow_period)
    start = max(LOOKBACK, slow_period, 14 + 1)
    indices: list[int] = []
    rows: list[dict[str, float]] = []
    for t in range(start, len(closes)):
        if fast[t] is None or slow[t] is None or fast[t - 1] is None or slow[t - 1] is None:
            continue
        if closes[t] <= 0:
            continue
        row = _bar_row(bars, t, closes, fast, slow)
        for k in REGIME_KEYS:
            row[f"regime_{k}"] = 1.0 if k == regime_key else 0.0
        indices.append(t)
        rows.append(row)
    return indices, rows


def single_feature_at(
    bars: Sequence[dict],
    t: int,
    regime_key: str,
    fast_period: int = FAST_PERIOD,
    slow_period: int = SLOW_PERIOD,
) -> dict[str, float] | None:
    """Riga della sola barra t (per l'inferenza): None se la storia non basta."""
    if regime_key not in REGIME_KEYS or t < max(LOOKBACK, slow_period, 15):
        return None
    closes = [float(b["close"]) for b in bars[: t + 1]]
    fast = ema_series(closes, fast_period)
    slow = ema_series(closes, slow_period)
    if fast[t] is None or slow[t] is None or fast[t - 1] is None or slow[t - 1] is None:
        return None
    row = _bar_row(bars, t, closes, fast, slow)
    for k in REGIME_KEYS:
        row[f"regime_{k}"] = 1.0 if k == regime_key else 0.0
    return row
