"""Dataset del filtro volatilita' (modello unico) letto dal DB ``finance_mysql``.

Feature: le 36 colonne della tabella proposta (9 funzioni x 4 orizzonti), righe
orarie chiuse; le 4 colonne ``regime_*`` sono state tolte il 18/12/2026.  Etichetta: 1 se la volatilita' realizzata
dell'ora che inizia alla chiusura della candela (t1 = ts + 60 min) e' maggiore
di quella dell'ora precedente, altrimenti 0.

Volatilita' = deviazione standard dei 60 rendimenti logaritmici al minuto
(close del minuto i / close del minuto i-1) dentro la finestra di 60 minuti.
Servono tutti i 61 close della finestra (incl. quello del minuto precedente
l'inizio); se manca un minuto la riga non ha etichetta e si scarta.

Isolamento dei set: ``training_dataset_volatilita`` legge SOLO i 4 mesi di
``TRAIN_MONTHS``; i 4 mesi del secondo set sono raggiungibili solo dal test.
"""
from __future__ import annotations

import math
from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Iterable

import numpy as np

from .dataset_proposta import _repo, _simboli_con_giornaliere, confini_mese
from .proposta import ORA_MS, PROPOSTA_FEATURE_NAMES
from .regimes import REGIME_KEYS, TRAIN_MONTHS, regime

MIN_MS = 60_000
#: minuti di ogni finestra di volatilita'
ORE_VOL = 60


def vol_finestra(chiuse: dict[int, float], inizio: int) -> float | None:
    """Deviazione standard dei 60 rendimenti logaritmici al minuto in [inizio, +60m)."""
    valori = [chiuse.get(inizio - MIN_MS)]
    valori.extend(chiuse.get(inizio + i * MIN_MS) for i in range(ORE_VOL))
    if any(v is None for v in valori) or any(v <= 0 for v in valori):  # type: ignore[operator]
        return None
    ritorni = [math.log(b / a) for a, b in zip(valori, valori[1:])]  # type: ignore[arg-type]
    media = sum(ritorni) / len(ritorni)
    return math.sqrt(sum((r - media) ** 2 for r in ritorni) / len(ritorni))


def mese(sym: str, month: str, regime_key: str, dsn: str | None = None) -> dict:
    """Righe della tabella proposta + etichette di crescita volatilita' di una coppia-mese.

    Ritorna ``{"ts": [...], "righe": [...], "etichette": {ts: 0|1}}``; l'etichetta
    del mese e' calcolata con i minuti del mese stesso: restano senza etichetta
    l'ultima ora (v_succ incompleto) e la PRIMA riga del mese (v_prec chiede il close
    del minuto precedente, che sta nel mese prima).
    """
    start, end = confini_mese(month)
    repo = _repo(dsn)
    try:
        righe = repo.caratteristiche_proposta([sym], start, end, regime=regime_key).get(sym, [])
        candele = repo.barre_1m([sym], start, end).get(sym, [])
    finally:
        repo.chiudi()
    chiuse = {int(b["ts"]) // MIN_MS * MIN_MS: float(b["close"])
              for b in candele if b.get("close") is not None}
    etichette: dict[int, int] = {}
    for r in righe:
        ts = int(r["ts"])
        v_prec = vol_finestra(chiuse, ts)
        v_succ = vol_finestra(chiuse, ts + ORA_MS)
        if v_prec is None or v_succ is None:
            continue
        etichette[ts] = 1 if v_succ > v_prec else 0
    return {"ts": [int(r["ts"]) for r in righe], "righe": righe, "etichette": etichette}


def _righe_con_etichetta(sym: str, month: str, regime_key: str, dsn: str | None = None) -> dict:
    dati = mese(sym, month, regime_key, dsn)
    xs: list[list[float]] = []
    ys: list[int] = []
    for ts, riga in zip(dati["ts"], dati["righe"]):
        etichetta = dati["etichette"].get(ts)
        if etichetta is None:
            continue
        xs.append([float(riga[nome]) for nome in PROPOSTA_FEATURE_NAMES])
        ys.append(int(etichetta))
    return {"sym": sym, "month": month, "regime": regime_key, "X": xs, "y": ys}


def training_dataset_volatilita(
    symbols: Iterable[str] | None = None,
    workers: int = 8,
    dsn: str | None = None,
) -> dict:
    """Dataset dei 4 mesi di addestramento (``TRAIN_MONTHS``), etichetta = crescita volatilita'."""
    syms = list(symbols) if symbols is not None else _simboli_con_giornaliere(dsn)
    jobs = [{"sym": s, "month": m, "regime": k, "dsn": dsn}
            for m, k in sorted(TRAIN_MONTHS.items()) for s in syms]
    xs: list[list[float]] = []
    ys: list[int] = []
    pairs: list[str] = []
    months: list[str] = []
    per_pair: dict[str, int] = {}
    per_regime: dict[str, int] = {k: 0 for k in REGIME_KEYS}
    if jobs:
        with ProcessPoolExecutor(max_workers=max(1, min(workers, len(jobs)))) as ex:
            futs = {ex.submit(_righe_con_etichetta, j["sym"], j["month"], j["regime"], j["dsn"]): j
                    for j in jobs}
            for fut in as_completed(futs):
                j = futs[fut]
                res = fut.result()
                xs.extend(res["X"])
                ys.extend(res["y"])
                pairs.extend([j["sym"]] * len(res["y"]))
                months.extend([j["month"]] * len(res["y"]))
                per_pair[f"{j['month']}:{j['sym']}"] = len(res["y"])
                per_regime[j["regime"]] += len(res["y"])

    X = np.asarray(xs, dtype=np.float32).reshape(-1, len(PROPOSTA_FEATURE_NAMES))
    y = np.asarray(ys, dtype=np.int8)
    return {
        "X": X, "y": y, "pair": pairs, "month": months,
        "features": list(PROPOSTA_FEATURE_NAMES),
        "per_pair": per_pair, "per_regime": per_regime,
        "symbols": sorted(set(pairs)),
        "months": sorted(set(months)),
        "rows": int(len(ys)),
        "grow_rate": float(y.mean()) if len(y) else 0.0,
        "labels": {k: regime(k).label for k in REGIME_KEYS},
    }
