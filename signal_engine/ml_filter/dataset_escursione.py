"""Dataset del filtro d'ingresso «escursione» (bias di escursione dopo t1).

Tre bersagli costruiti sulle stesse punte dell'orizzonte successivo alla candela
oraria (``ORE_ORIZZONTE`` = 72 ore = 3 giorni):

    P  = apertura della prima candela della finestra (prezzo a t1)
    M  = massimo (high) toccato in [t1, t1+72h)
    m  = minimo (low) toccato in [t1, t1+72h)
    bias = ((M - P) - (P - m)) / (M - m)   in [-1, +1]

    caso2    : y = 1 se bias > 1/3   (salita > 2x discesa)
    caso3    : y = 1 se bias > 1/2   (salita > 3x discesa)
    specchio : y = 1 se bias < -1/3  (discesa > 2x salita)

La finestra comincia a t1 = ts + 60 min (chiusura della candela oraria: l'ora
che la strategia vive dopo il segnale) e va per 72 ore consecutive; se manca
anche un minuto di una delle ore la riga non ha etichetta e si scarta.  Il
conteggio scorre 72 barre orarie aggregate dai 1m (max/min di 60 minuti = stesse
punte della lettura al minuto) invece di 4320 candele 1m.  Le feature sono le
36 colonne multi-orizzonte della tabella proposta (senza le ``regime_*``).

Le ultime 72 ore di ogni coppia-mese restano senza etichetta (la finestra esce
dal mese): ~12% in meno di righe rispetto all'orizzonte di un'ora.

Isolamento dei set: ``training_dataset_escursione`` legge SOLO i mesi di
``TRAIN_MONTHS``; i mesi del secondo set sono raggiungibili solo dal test.
"""
from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor, as_completed
from typing import Any, Iterable

import numpy as np

from .dataset_proposta import _repo, _simboli_con_giornaliere, confini_mese
from .proposta import ORA_MS, PROPOSTA_FEATURE_NAMES
from .regimes import TRAIN_MONTHS

MIN_MS = 60_000
#: un'ora in millisecondi (stesso valore di ``proposta.ORA_MS``, alias esplicito
#: perche' qui l'unita' di lettura e' la barra oraria aggregata dai 1m)
ORE_MS = ORA_MS
MIN_ORE = 60
#: orizzonte della finestra di escursione, in ore (3 giorni)
ORE_ORIZZONTE = 72
#: casi (le chiavi dei tre modelli) e soglie sul bias
CASI: tuple[str, ...] = ("caso2", "caso3", "specchio")
SOGLIE: dict[str, tuple[str, float]] = {
    "caso2": (">", 1 / 3),
    "caso3": (">", 0.5),
    "specchio": ("<", -1 / 3),
}


def bias_escursione(P: float, M: float, m: float) -> float | None:
    """Sbilanciamento di escursione in [-1, +1]; None se il prezzo non si e' mosso.

    E' None anche quando P sta fuori da [m, M] (candela 1m corrotta: open fuori
    da low/high): in quel caso il bias uscirebbe da [-1, +1] e la riga si scarta.
    """
    rng = M - m
    if rng <= 0 or P <= 0 or P < m or P > M:
        return None
    return ((M - P) - (P - m)) / rng


def etichette_da_bias(bias: float) -> dict[str, int]:
    """I tre bersagli (0/1) a partire dal bias."""
    fuori: dict[str, int] = {}
    for caso in CASI:
        op, soglia = SOGLIE[caso]
        fuori[caso] = int(bias > soglia) if op == ">" else int(bias < soglia)
    return fuori


def barre_orarie(barre: dict[int, dict]) -> dict[int, tuple[float, float, float, int]]:
    """Aggrega le candele 1m in ore: ``{ora_inizio: (open, high, low, minuti)}``.

    ``open`` e' quella del primo minuto presente, ``high``/``low`` sono le punte
    dell'ora (identiche a quelle lette al minuto), ``minuti`` e' quante candele
    1m dell'ora sono presenti: un'ora incompleta (< 60) non entra in finestra.
    """
    ore: dict[int, list] = {}
    for ts, b in barre.items():
        ora = (int(ts) // ORE_MS) * ORE_MS
        hi, lo = float(b["high"]), float(b["low"])
        voce = ore.get(ora)
        if voce is None:
            ore[ora] = [float(b["open"]), hi, lo, 1]
        else:
            if hi > voce[1]:
                voce[1] = hi
            if lo < voce[2]:
                voce[2] = lo
            voce[3] += 1
    return {k: (v[0], v[1], v[2], v[3]) for k, v in ore.items()}


def escursione_finestra(
    ore: dict[int, tuple[float, float, float, int]], inizio: int
) -> tuple[float, float, float] | None:
    """(P, M, m) della finestra [inizio, inizio+72h) di barre orarie, o None.

    ``ore`` e' l'uscita di ``barre_orarie`` (chiavi allineate all'ora).
    ``inizio`` = t1 = ts + 60 min, allineato all'ora.  Servono tutte le 72 ore
    consecutive e ognuna con 60 minuti: un buco lascia la riga senza etichetta.
    """
    P: float | None = None
    M: float | None = None
    m: float | None = None
    for i in range(ORE_ORIZZONTE):
        v = ore.get(inizio + i * ORE_MS)
        if v is None or v[3] < MIN_ORE:
            return None
        if i == 0:
            P = v[0]
        hi, lo = v[1], v[2]
        M = hi if M is None else max(M, hi)
        m = lo if m is None else min(m, lo)
    if P is None or M is None or m is None or P <= 0:
        return None
    return P, M, m


def mese(sym: str, month: str, regime_key: str | None = None, dsn: str | None = None) -> dict:
    """Righe della tabella proposta (36 colonne) + bias e tre etichette di una coppia-mese.

    ``regime_key`` resta per compatibilita' con il chiamante ma NON entra nelle
    feature: ``caratteristiche_proposta`` si chiama senza regime e le colonne
    ``regime_*`` non vengono generate.

    Ritorna ``{"ts": [...], "righe": [...], "bias": {ts: float},
    "etichette": {caso: {ts: 0|1}}, "scarti": {...}}``.  Restano senza etichetta le
    ultime 72 ore del mese (la loro finestra [t1, t1+72h) esce dal mese), piu' le
    righe con finestra incompleta (minuto mancante), ora piatta (M == m) o P
    fuori da [m, M]; i motivi sono contati in ``scarti``.
    """
    start, end = confini_mese(month)
    repo = _repo(dsn)
    try:
        righe = repo.caratteristiche_proposta([sym], start, end, regime=None).get(sym, [])
        candele = repo.barre_1m([sym], start, end).get(sym, [])
    finally:
        repo.chiudi()
    barre: dict[int, Any] = {}
    for b in candele:
        k0 = int(b["ts"]) // MIN_MS * MIN_MS
        prev = barre.get(k0)
        if prev is None:
            barre[k0] = b
        else:
            # stesso minuto ripetuto: si uniscono le punte, l'open resta il primo
            barre[k0] = {**b, "open": prev["open"],
                         "high": max(float(prev["high"]), float(b["high"])),
                         "low": min(float(prev["low"]), float(b["low"]))}
    ore = barre_orarie(barre)
    bias: dict[int, float] = {}
    etichette: dict[str, dict[int, int]] = {c: {} for c in CASI}
    scarti = {"finestra_incompleta": 0, "bias_none": 0}
    for r in righe:
        ts = int(r["ts"])
        esito = escursione_finestra(ore, ts + ORA_MS)
        if esito is None:
            scarti["finestra_incompleta"] += 1
            continue
        val = bias_escursione(*esito)
        if val is None:
            scarti["bias_none"] += 1
            continue
        bias[ts] = val
        for caso, y in etichette_da_bias(val).items():
            etichette[caso][ts] = y
    return {"ts": [int(r["ts"]) for r in righe], "righe": righe,
            "bias": bias, "etichette": etichette, "scarti": scarti}


def _righe_con_etichetta(sym: str, month: str, dsn: str | None = None,
                         passo_ore: int = 0) -> dict:
    dati = mese(sym, month, None, dsn)
    xs: list[list[float]] = []
    ts_out: list[int] = []
    ys: dict[str, list[int]] = {c: [] for c in CASI}
    for ts, riga in zip(dati["ts"], dati["righe"]):
        if ts not in dati["bias"]:
            continue
        xs.append([float(riga[nome]) for nome in PROPOSTA_FEATURE_NAMES])
        ts_out.append(ts)
        for caso in CASI:
            ys[caso].append(int(dati["etichette"][caso][ts]))
    if passo_ore > 0 and ts_out:
        # finestre non sovrapposte: una riga ogni ``passo_ore`` ore.  Le etichette
        # guardano 72 ore avanti, quindi due righe a distanza minore condividono
        # quasi tutta la finestra e non sono esempi indipendenti.
        passo_ms = int(passo_ore * ORE_MS)
        tenuti: list[int] = []
        ultimo: int | None = None
        for i in sorted(range(len(ts_out)), key=lambda j: ts_out[j]):
            if ultimo is None or ts_out[i] >= ultimo + passo_ms:
                tenuti.append(i)
                ultimo = ts_out[i]
        xs = [xs[i] for i in tenuti]
        ts_out = [ts_out[i] for i in tenuti]
        ys = {c: [ys[c][i] for i in tenuti] for c in CASI}
    return {"sym": sym, "month": month, "X": xs, "ts": ts_out, "y": ys,
            "scarti": dati["scarti"]}


def training_dataset_escursione(
    symbols: Iterable[str] | None = None,
    workers: int = 8,
    dsn: str | None = None,
    passo_ore: int = 0,
) -> dict:
    """Dataset dei 4 mesi di addestramento (``TRAIN_MONTHS``) con i tre bersagli.

    ``passo_ore > 0`` tiene una riga ogni ``passo_ore`` ore per coppia-mese
    (finestre non sovrapposte; vedi ``_righe_con_etichetta``).
    """
    syms = list(symbols) if symbols is not None else _simboli_con_giornaliere(dsn)
    jobs = [{"sym": s, "month": m} for m in sorted(TRAIN_MONTHS) for s in syms]
    xs: list[list[float]] = []
    ts_all: list[int] = []
    ys: dict[str, list[int]] = {c: [] for c in CASI}
    pairs: list[str] = []
    months: list[str] = []
    per_pair: dict[str, int] = {}
    scarti_tot = {"finestra_incompleta": 0, "bias_none": 0}
    if jobs:
        with ProcessPoolExecutor(max_workers=max(1, min(workers, len(jobs)))) as ex:
            futs = {ex.submit(_righe_con_etichetta, j["sym"], j["month"], dsn,
                              passo_ore): j for j in jobs}
            for fut in as_completed(futs):
                j = futs[fut]
                res = fut.result()
                xs.extend(res["X"])
                ts_all.extend(res["ts"])
                for caso in CASI:
                    ys[caso].extend(res["y"][caso])
                for k, v in res.get("scarti", {}).items():
                    scarti_tot[k] = scarti_tot.get(k, 0) + int(v)
                n = len(res["X"])
                pairs.extend([j["sym"]] * n)
                months.extend([j["month"]] * n)
                per_pair[f"{j['month']}:{j['sym']}"] = n

    X = np.asarray(xs, dtype=np.float32).reshape(-1, len(PROPOSTA_FEATURE_NAMES))
    y = {caso: np.asarray(ys[caso], dtype=np.int8) for caso in CASI}
    return {
        "X": X, "y": y, "ts": ts_all, "pair": pairs, "month": months,
        "features": list(PROPOSTA_FEATURE_NAMES),
        "per_pair": per_pair,
        "symbols": sorted(set(pairs)),
        "months": sorted(set(months)),
        "rows": int(len(pairs)),
        "scarti": scarti_tot,
        "rates": {caso: float(y[caso].mean()) if len(y[caso]) else 0.0 for caso in CASI},
    }
