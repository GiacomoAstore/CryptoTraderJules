"""Set di addestramento del filtro Random Forest — SOLO primo set di dati.

Il set di addestramento e' il primo scaricato: un mese per regime di mercato
(2025-09, 2026-02, 2026-08, 2026-11) x 17 coppie, candele 60m.

`training_dataset(regime_key)` risolve il mese da `regimes.train_month(key)` e
non ha alcun parametro per passare un mese: i 4 mesi di validazione non sono
raggiungibili da qui (vedi regimes.py).  Ogni zip viene letto in streaming,
senza tenere in memoria le candele 1m.
"""
from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Iterable

import numpy as np

from .features import (
    FAST_PERIOD,
    SLOW_PERIOD,
    TIMEFRAME_MINUTES,
    FEATURE_NAMES,
    feature_rows,
)
from .regimes import REGIME_KEYS, regime, train_month

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATA_DIR = ROOT / "data" / "market" / "1m"


def _ts_ms(raw: str) -> int:
    """open_time Binance Vision: millisecondi (i file recenti usano i microsecondi)."""
    ts = int(raw)
    return ts // 1000 if ts > 10 ** 15 else ts


def load_month_closes(path: Path, minutes: int = TIMEFRAME_MINUTES) -> list[float]:
    """Close di ogni bucket da `minutes` di uno zip Binance Vision 1m, in ordine.

    Il close di un bucket e' l'ultimo close 1m del bucket; i bucket senza
    candele (buchi del file) semplicemente non producono un close, non si
    interpolano.
    """
    step = minutes * 60_000
    closes: list[float] = []
    cur_bucket: int | None = None
    cur_close = 0.0
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8")):
                bucket = _ts_ms(row[0]) // step
                if cur_bucket is not None and bucket != cur_bucket:
                    closes.append(cur_close)
                cur_bucket = bucket
                cur_close = float(row[4])
    if cur_bucket is not None:
        closes.append(cur_close)
    return closes


def symbols_with_month(data_dir: Path, month: str) -> list[str]:
    """Coppie che hanno lo zip del mese in `<data_dir>/<COPPIA>/`."""
    return sorted(
        p.name for p in data_dir.iterdir()
        if p.is_dir() and (p / f"{p.name}-1m-{month}.zip").is_file()
    )


def training_dataset(
    regime_key: str,
    data_dir: Path | None = None,
    symbols: Iterable[str] | None = None,
    fast_period: int = FAST_PERIOD,
    slow_period: int = SLOW_PERIOD,
) -> dict:
    """X (n x 6 float32), y (n int8), pair (n str) per il mese di addestramento del regime.

    Etichetta y=1 se il close dell'ora successiva e' maggiore di quello della
    barra t (rialzo), 0 se minore o uguale (ribasso).  L'ultima barra del mese
    non ha un'ora successiva: si scarta.
    """
    if regime_key not in REGIME_KEYS:
        raise KeyError(f"regime sconosciuto '{regime_key}'. Validi: {list(REGIME_KEYS)}")
    month = train_month(regime_key)
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    syms = list(symbols) if symbols is not None else symbols_with_month(base, month)

    xs: list[list[float]] = []
    ys: list[int] = []
    pairs: list[str] = []
    per_pair: dict[str, int] = {}
    missing: list[str] = []
    for sym in syms:
        path = base / sym / f"{sym}-1m-{month}.zip"
        if not path.is_file():
            missing.append(sym)
            continue
        closes = load_month_closes(path)
        indices, rows = feature_rows(closes, fast_period, slow_period)
        n = 0
        for idx, feats in zip(indices, rows):
            if idx + 1 >= len(closes):
                continue  # nessuna ora successiva: niente etichetta
            xs.append([feats[name] for name in FEATURE_NAMES])
            ys.append(1 if closes[idx + 1] > closes[idx] else 0)
            pairs.append(sym)
            n += 1
        per_pair[sym] = n

    X = np.asarray(xs, dtype=np.float32).reshape(-1, len(FEATURE_NAMES))
    y = np.asarray(ys, dtype=np.int8)
    return {
        "regime": regime_key,
        "month": month,
        "label": regime(regime_key).label,
        "X": X,
        "y": y,
        "pair": pairs,
        "features": list(FEATURE_NAMES),
        "per_pair": per_pair,
        "missing": missing,
        "rows": int(len(ys)),
        "up_rate": float(y.mean()) if len(y) else 0.0,
    }
