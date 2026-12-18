"""Dataset del filtro "tabella proposta" letto dal DB ``finance_mysql``.

Niente zip: le feature vengono da ``MarketDataRepository.caratteristiche_proposta``
(36 colonne: 9 funzioni x 4 orizzonti 1h/4h/1d/3d) piu' le 4 colonne uno-a-uno
del regime; l'etichetta e' il rialzo dell'ora successiva sulle candele 60m.

Isolamento dei set (stesso schema di ``dataset``/``dataset_single``):
``training_dataset_proposta`` legge SOLO i 4 mesi di ``TRAIN_MONTHS``; i 4 mesi
del secondo set non sono raggiungibili da qui.  La validazione si fa in
``scripts/eval_rf_proposta.py`` con ``regime_for_validation_month``.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Iterable

import numpy as np

from .proposta import ORA_MS, PROPOSTA_FEATURE_NAMES
from .regimes import REGIME_KEYS, TRAIN_MONTHS, regime


def confini_mese(month: str) -> tuple[str, str]:
    """('YYYY-MM-01', 'YYYY-MM-01' del mese dopo) in UTC."""
    anno, mese_num = int(month[:4]), int(month[5:7])
    dopo = f"{anno + (mese_num // 12)}-{(mese_num % 12) + 1:02d}-01"
    return f"{month}-01", dopo


def _repo(dsn: str | None = None):
    try:  # importato come pacchetto signal_engine.ml_filter
        from ..market_data import MarketDataRepository
    except ImportError:  # signal_engine nel sys.path: ml_filter di primo livello
        from market_data import MarketDataRepository
    return MarketDataRepository(dsn)


def mese(sym: str, month: str, regime_key: str, dsn: str | None = None) -> dict:
    """Righe della tabella proposta e chiusure orarie di una coppia-mese, dal DB.

    Ritorna ``{"ts": [...], "righe": [{colonna: valore}], "chiusure": {ts: close}}``:
    ``ts`` sono le candele orarie chiuse (inizio barra, ms UTC), ``chiusure`` le
    serve per l'etichetta (close della candela successiva).
    """
    start, end = confini_mese(month)
    repo = _repo(dsn)
    try:
        righe = repo.caratteristiche_proposta([sym], start, end, regime=regime_key).get(sym, [])
        barre = repo.barre(minuti=60, simboli=[sym], start=start, end=end).get(sym, [])
    finally:
        repo.chiudi()
    chiusure = {int(b["ts"]): float(b["close"]) for b in barre}
    return {"ts": [int(r["ts"]) for r in righe], "righe": righe, "chiusure": chiusure}


def _righe_con_etichetta(sym: str, month: str, regime_key: str, dsn: str | None = None) -> dict:
    dati = mese(sym, month, regime_key, dsn)
    chiusure = dati["chiusure"]
    xs: list[list[float]] = []
    ys: list[int] = []
    for ts, riga in zip(dati["ts"], dati["righe"]):
        c0 = chiusure.get(ts)
        c1 = chiusure.get(ts + ORA_MS)
        if c0 is None or c1 is None:
            continue
        xs.append([float(riga[nome]) for nome in PROPOSTA_FEATURE_NAMES])
        ys.append(1 if c1 > c0 else 0)
    return {"sym": sym, "month": month, "regime": regime_key, "X": xs, "y": ys,
            "features": len(dati["righe"][0]) if dati["righe"] else 0}


def _simboli_con_giornaliere(dsn: str | None = None) -> list[str]:
    """Codici con minuti e giornaliere di mercato nel DB (tutte e 17 le coppie con minuti).

    Giornaliere: le 10 coppie dello storico investing e le 7 coppie Binance (APT ATOM BCH
    LTC TRX UNI XLM) caricate da `scripts/caricare_giornaliere_binance.py` (candele 1d
    Binance dal listino).  Servono almeno 400 giorni prima del mese per l'avviamento di
    Bollinger 20, RSI 14, ADX 14 e StochRSI a 3 giorni.
    """
    repo = _repo(dsn)
    try:
        return sorted(set(repo.simboli(minuti=1)) & set(repo.simboli(minuti=1440)))
    finally:
        repo.chiudi()


def training_dataset_proposta(
    symbols: Iterable[str] | None = None,
    workers: int = 8,
    dsn: str | None = None,
) -> dict:
    """Dataset dei 4 mesi di addestramento (``TRAIN_MONTHS``), un regime per mese.

    Se ``symbols`` e' None si prendono i codici che hanno sia minuti sia
    giornaliere nel DB (gli altri non possono avere le colonne 1d / 3d).
    """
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
        "up_rate": float(y.mean()) if len(y) else 0.0,
        "labels": {k: regime(k).label for k in REGIME_KEYS},
    }
