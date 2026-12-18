"""Set di addestramento del modello Random Forest unico (tutti i 4 mesi train).

Stessi dati del filtro per regime — primo set: 2025-09, 2026-02, 2026-08,
2026-11 x 17 coppie, candele 60m — ma in un solo set di righe: la colonna del
regime (one-hot) dice da quale mese viene la riga.  I 4 mesi di validazione
non sono raggiungibili da qui (`TRAIN_MONTHS` contiene solo il primo set).

`load_month_hourly_bars(path)` legge lo zip 1m in streaming e costruisce una
barra 60m per bucket con open/high/low/close/volume e ts = inizio del bucket.
"""
from __future__ import annotations

import csv
import io
import zipfile
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Iterable

import numpy as np

from .dataset import DEFAULT_DATA_DIR, symbols_with_month
from .features import FAST_PERIOD, SLOW_PERIOD, TIMEFRAME_MINUTES
from .features_single import SINGLE_FEATURE_NAMES, single_feature_rows
from .regimes import REGIME_KEYS, TRAIN_MONTHS, regime


def _ts_ms(raw: str) -> int:
    ts = int(raw)
    return ts // 1000 if ts > 10 ** 15 else ts


def load_month_hourly_bars(path: Path, minutes: int = TIMEFRAME_MINUTES) -> list[dict]:
    """Candele da `minutes` (OHLCV) di uno zip 1m Binance Vision, in ordine."""
    step = minutes * 60_000
    bars: list[dict] = []
    cur: dict | None = None
    with zipfile.ZipFile(path) as z:
        with z.open(z.namelist()[0]) as fh:
            for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8")):
                ts = _ts_ms(row[0])
                b = ts // step
                o, h, l, c, v = (float(row[1]), float(row[2]), float(row[3]),
                                 float(row[4]), float(row[5]))
                if cur is None or b != cur["_b"]:
                    if cur is not None:
                        bars.append(cur)
                    cur = {"_b": b, "ts": b * step, "open": o, "high": h,
                           "low": l, "close": c, "volume": v}
                else:
                    cur["high"] = max(cur["high"], h)
                    cur["low"] = min(cur["low"], l)
                    cur["close"] = c
                    cur["volume"] += v
    if cur is not None:
        bars.append(cur)
    for bar in bars:
        bar.pop("_b", None)
    return bars


def _month_rows(job: dict) -> dict:
    path = Path(job["path"])
    regime_key = job["regime"]
    bars = load_month_hourly_bars(path, job["minutes"])
    indices, rows = single_feature_rows(bars, regime_key, job["fast_period"], job["slow_period"])
    xs: list[list[float]] = []
    ys: list[int] = []
    pairs: list[str] = []
    for idx, feats in zip(indices, rows):
        if idx + 1 >= len(bars):
            continue
        xs.append([feats[name] for name in SINGLE_FEATURE_NAMES])
        ys.append(1 if bars[idx + 1]["close"] > bars[idx]["close"] else 0)
        pairs.append(job["sym"])
    return {"sym": job["sym"], "month": job["month"], "X": xs, "y": ys, "pair": pairs,
            "bars": len(bars), "rows": len(ys)}


def single_training_dataset(
    data_dir: Path | None = None,
    symbols: Iterable[str] | None = None,
    fast_period: int = FAST_PERIOD,
    slow_period: int = SLOW_PERIOD,
    days: int | None = None,
    workers: int = 8,
) -> dict:
    """Dataset unico (4 mesi train).  `days` limita le righe per coppia-mese (prove rapide)."""
    base = Path(data_dir) if data_dir else DEFAULT_DATA_DIR
    jobs: list[dict] = []
    missing: list[str] = []
    for month, regime_key in sorted(TRAIN_MONTHS.items()):
        syms = list(symbols) if symbols is not None else symbols_with_month(base, month)
        for sym in syms:
            path = base / sym / f"{sym}-1m-{month}.zip"
            if not path.is_file():
                missing.append(f"{month}:{sym}")
                continue
            jobs.append({"path": str(path), "sym": sym, "month": month, "regime": regime_key,
                         "minutes": TIMEFRAME_MINUTES, "fast_period": fast_period,
                         "slow_period": slow_period})

    xs: list[list[float]] = []
    ys: list[int] = []
    pairs: list[str] = []
    months: list[str] = []
    per_pair: dict[str, int] = {}
    per_regime: dict[str, int] = {k: 0 for k in REGIME_KEYS}
    with ProcessPoolExecutor(max_workers=max(1, min(workers, len(jobs)))) as ex:
        futs = {ex.submit(_month_rows, j): j for j in jobs}
        for fut in as_completed(futs):
            j = futs[fut]
            res = fut.result()
            rows_x, rows_y, rows_p = res["X"], res["y"], res["pair"]
            if days:
                limit = int(days) * 24
                rows_x, rows_y, rows_p = rows_x[-limit:], rows_y[-limit:], rows_p[-limit:]
            xs.extend(rows_x)
            ys.extend(rows_y)
            pairs.extend(rows_p)
            months.extend([j["month"]] * len(rows_y))
            key = f"{j['month']}:{j['sym']}"
            per_pair[key] = len(rows_y)
            per_regime[j["regime"]] += len(rows_y)

    X = np.asarray(xs, dtype=np.float32).reshape(-1, len(SINGLE_FEATURE_NAMES))
    y = np.asarray(ys, dtype=np.int8)
    return {
        "X": X, "y": y, "pair": pairs, "month": months,
        "features": list(SINGLE_FEATURE_NAMES),
        "per_pair": per_pair, "per_regime": per_regime, "missing": missing,
        "rows": int(len(ys)),
        "up_rate": float(y.mean()) if len(y) else 0.0,
        "symbols": sorted({p.split(":")[1] for p in per_pair}),
        "months": sorted({p.split(":")[0] for p in per_pair}),
        "labels": {k: regime(k).label for k in REGIME_KEYS},
    }
