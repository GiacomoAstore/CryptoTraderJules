"""Dataset della strategia giornaliera su indici e commodity (DB finance_mysql).

Niente minuti: le candele sono giornaliere, lette da ``FINANCE.ASSET_VALORI``
(fonte ``investing``), e il contesto macro viene dalle serie FRED della stessa
tabella (fonte ``apifred``), allineate per **data di pubblicazione** (``data_pubb``)
con regola stretta: si usa solo cio' che era gia' pubblico prima della seduta.

Etichetta: direzione del giorno successivo, ``y = 1`` se close(t+1) > close(t).
Le feature usano solo il passato (rolling backward), quindi il dataset si puo'
costruire su tutta la storia senza far filtrare il futuro in addestramento.

Due trappole chiuse qui, da non riaprire:
- ``data_pubb`` e' NULL su molte righe (VIXCLS 8.195/9.339, DGS10 11.347/16.223,
  CPIAUCSL 299/960, FEDFUNDS 502/871): riempire con ``data`` farebbe entrare il CPI
  nel dataset ~6 settimane prima che esista. Si usa il ritardo mediano della serie
  (piu' 5 giorni per le serie mensili), mai meno di 1 giorno.
- le macro non vengono riempite con 0 (0 = «non c'e'»): le sedute senza macro
  pubblicata si scartano, cosi' il modello non puo' riconoscere l'epoca dallo zero.

Universo: i 19 strumenti liquidi scelti fra quelli con giornaliere a DB (14 indici,
5 commodity), vedi ``ASSET_GIORNALIERI``.
"""
from __future__ import annotations

import math
from typing import Any, Iterable

import numpy as np
import pandas as pd

try:  # importato come pacchetto signal_engine.ml_filter
    from ..market_data import _serie_adx, _serie_bollinger, _serie_rsi
except ImportError:  # signal_engine nel sys.path: ml_filter di primo livello
    from market_data import _serie_adx, _serie_bollinger, _serie_rsi

try:
    from .dataset_proposta import _repo
except ImportError:
    from dataset_proposta import _repo

# Indici e commodity scelti fra quelli con giornaliere a DB (investing).
ASSET_GIORNALIERI: list[str] = [
    "sp500", "nasdaq100", "dowjones", "dax40", "eurostoxx50", "ftsemib", "cac40",
    "ibex35", "stoxxeurope600", "aus200", "hsi", "kospi", "n225", "nsei",
    "gold", "silver", "oil", "natural-gas", "copper",
]

# Serie FRED (fonte apifred) usate come contesto macro, per codice e forma.
MACRO_SERIE: dict[str, str] = {
    "VIXCLS": "vix",
    "DGS10": "dgs10",
    "T10Y2Y": "pendenza_10_2",
    "FEDFUNDS": "fedfunds",
    "CPIAUCSL": "cpi",
    "UNRATE": "unrate",
}
SERIE_GIORNALIERE = ("VIXCLS", "DGS10", "T10Y2Y")
SERIE_MENSILI = ("FEDFUNDS", "CPIAUCSL", "UNRATE")

COLONNE_MACRO: list[str] = [
    "vix", "vix_chg_5", "pendenza_10_2", "dgs10_chg_20", "fedfunds", "cpi_yoy", "unrate",
]

FEATURE_GIORNALIERO: list[str] = [
    # momentum (studi: 1-4 settimane)
    "ret_1d", "ret_5d", "ret_20d", "ret_60d",
    # volatilita'
    "vol_5", "vol_20", "vol_ratio",
    # trend / posizione
    "dist_sma20", "dist_sma50", "dist_sma200", "rsi_14", "adx_14", "bb_pos",
    # forma della candela
    "range_rel", "chiusura_rel",
    # volume (ha_volume dice se il giorno ha volume: sp500 e n225 non ce l'hanno mai)
    "volume_rel", "ha_volume",
    # contesto macro (pubblicato prima della seduta)
    *COLONNE_MACRO,
]

# Avvio minimo: SMA 200 piu' 60 giorni di rendimento piu' 20 di volatilita'.
AVVIO_GIORNI = 210


def carica_barre(codici: Iterable[str] | None = None, dsn: str | None = None) -> pd.DataFrame:
    """Candele giornaliere (fonte investing) in un DataFrame: codice, data, o/h/l/c, volume."""
    codici = list(codici) if codici is not None else ASSET_GIORNALIERI
    repo = _repo(dsn)
    try:
        per_codice = repo.giornaliere(codici, fonte="investing")
    finally:
        repo.chiudi()
    pezzi = []
    for cod, barre in per_codice.items():
        if not barre:
            continue
        df = pd.DataFrame(barre)
        df["codice"] = cod
        df["data"] = pd.to_datetime(df["ts"], unit="ms")
        pezzi.append(df[["codice", "data", "open", "high", "low", "close", "volume"]])
    if not pezzi:
        return pd.DataFrame(columns=["codice", "data", "open", "high", "low", "close", "volume"])
    df = pd.concat(pezzi, ignore_index=True)
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return (df.dropna(subset=["open", "high", "low", "close"])
              .query("close > 0 and open > 0")
              .reset_index(drop=True))


def _valore_macro(repo: Any, codice: str) -> pd.DataFrame:
    sql = (
        "SELECT data, data_pubb, valore FROM FINANCE.ASSET_VALORI"
        " WHERE codice = %s AND fonte = 'apifred' AND valore IS NOT NULL"
        " ORDER BY data"
    )
    righe = repo._query(sql, [codice])  # noqa: SLF001 - nessuna via pubblica con data_pubb
    df = pd.DataFrame(righe, columns=["data", "pubb", "valore"])
    df["data"] = pd.to_datetime(df["data"])
    df["pubb"] = pd.to_datetime(df["pubb"])
    df["valore"] = pd.to_numeric(df["valore"], errors="coerce")
    df = df.dropna(subset=["valore"]).reset_index(drop=True)
    ritardo = (df["pubb"] - df["data"]).dt.days
    positivi = ritardo[ritardo > 0]
    ritardo_mediano = max(int(positivi.median()), 1) if len(positivi) else 1
    if codice in SERIE_MENSILI:
        ritardo_mediano += 5  # margine per i mesi con pubblicazione tardiva
    df["pubb"] = df["pubb"].fillna(df["data"] + pd.Timedelta(days=ritardo_mediano))
    return df


def carica_macro(dsn: str | None = None) -> pd.DataFrame:
    """Serie macro derivate, indicizzate per data di pubblicazione (``pubb``)."""
    repo = _repo(dsn)
    try:
        grezze = {cod: _valore_macro(repo, cod) for cod in MACRO_SERIE}
    finally:
        repo.chiudi()

    parti: list[pd.DataFrame] = []
    for cod in SERIE_GIORNALIERE:
        nome = MACRO_SERIE[cod]
        df = grezze[cod].sort_values("data")
        parti.append(df.assign(**{nome: df["valore"]})[["pubb", nome]])

    df_vix = grezze["VIXCLS"].sort_values("data")
    parti.append(df_vix.assign(vix_chg_5=df_vix["valore"] / df_vix["valore"].shift(5) - 1.0)[["pubb", "vix_chg_5"]])
    df_10 = grezze["DGS10"].sort_values("data")
    parti.append(df_10.assign(dgs10_chg_20=df_10["valore"] - df_10["valore"].shift(20))[["pubb", "dgs10_chg_20"]])

    # Mensili: tassi Fed, inflazione (variazione annua), disoccupazione.
    df_ff = grezze["FEDFUNDS"].sort_values("data")
    parti.append(df_ff.assign(fedfunds=df_ff["valore"])[["pubb", "fedfunds"]])
    df_cpi = grezze["CPIAUCSL"].sort_values("data").reset_index(drop=True)
    parti.append(df_cpi.assign(cpi_yoy=df_cpi["valore"] / df_cpi["valore"].shift(12) - 1.0)[["pubb", "cpi_yoy"]])
    df_un = grezze["UNRATE"].sort_values("data")
    parti.append(df_un.assign(unrate=df_un["valore"])[["pubb", "unrate"]])

    macro = parti[0]
    for p in parti[1:]:
        macro = macro.merge(p, on="pubb", how="outer")
    macro = macro.groupby("pubb", as_index=False).last().sort_values("pubb").reset_index(drop=True)
    macro[COLONNE_MACRO] = macro[COLONNE_MACRO].ffill()
    return macro[["pubb"] + COLONNE_MACRO]


def _feature_asset(g: pd.DataFrame) -> pd.DataFrame:
    """Feature di un singolo strumento (il frame e' gia' ordinato per data).

    RSI, ADX e posizione di Bollinger vengono dalle funzioni di ``market_data``
    (stessa convenzione del resto del progetto); deviazione standard con ddof=0.
    """
    c = g["close"].astype(float)
    h = g["high"].astype(float)
    l = g["low"].astype(float)
    o = g["open"].astype(float)
    v = g["volume"].astype(float).fillna(0.0)
    out = pd.DataFrame(index=g.index)

    log_c = np.log(c)
    for k in (1, 5, 20, 60):
        out[f"ret_{k}d"] = log_c - log_c.shift(k)
    r1 = log_c.diff()
    out["vol_5"] = r1.rolling(5).std(ddof=0) * math.sqrt(252)
    out["vol_20"] = r1.rolling(20).std(ddof=0) * math.sqrt(252)
    out["vol_ratio"] = out["vol_5"] / out["vol_20"].replace(0.0, np.nan)
    for k in (20, 50, 200):
        out[f"dist_sma{k}"] = c / c.rolling(k).mean() - 1.0

    closes = c.to_list()
    out["rsi_14"] = pd.Series(_serie_rsi(closes, 14), index=g.index, dtype=float).fillna(50.0)
    out["adx_14"] = pd.Series(_serie_adx(h.to_list(), l.to_list(), closes, 14)["adx"],
                              index=g.index, dtype=float).fillna(0.0)
    out["bb_pos"] = pd.Series(_serie_bollinger(closes, 20)["bb_pos"], index=g.index,
                              dtype=float).fillna(0.5)

    out["range_rel"] = (h - l) / c
    escursione = (h - l).replace(0.0, np.nan)
    out["chiusura_rel"] = ((c - o) / escursione).fillna(0.5)
    vol_med = v.rolling(20).mean()
    # volume 0 = "non ce l'ha" oppure "dato perso": non e' un rapporto, va a NaN
    out["volume_rel"] = np.where((v > 0) & (vol_med > 0), v / vol_med - 1.0, np.nan)
    out["ha_volume"] = (v > 0).astype(float)
    return out


def costruisci_dataset(barre: pd.DataFrame | None = None, macro: pd.DataFrame | None = None,
                       dsn: str | None = None, codici: Iterable[str] | None = None) -> pd.DataFrame:
    """Una riga per (codice, giorno): feature, ``y`` (domani sale), ritorno e salto di calendario.

    - Le feature rolling usano solo il passato.
    - La macro si unisce per data di pubblicazione **strettamente precedente** al giorno
      (``allow_exact_matches=False``); le sedute senza macro pubblicata si scartano.
    - Le righe dei primi ``AVVIO_GIORNI`` giorni di ogni strumento e quelle senza giorno
      successivo (l'etichetta serve il close di t+1) vengono scartate.
    - ``ret_next_bps`` e' il rendimento semplice in punti base: (P(t+1)/P(t) - 1) * 10000.
    - ``gap_giorni`` e' la distanza di calendario fra t e t+1 (ponti e festivi).
    """
    if barre is None:
        barre = carica_barre(codici, dsn)
    if macro is None:
        macro = carica_macro(dsn)

    pezzi: list[pd.DataFrame] = []
    for cod, g in barre.groupby("codice", sort=False):
        g = g.sort_values("data").reset_index(drop=True)
        feat = _feature_asset(g)
        close = g["close"].astype(float)
        prossimo = close.shift(-1)
        righe = pd.concat([
            pd.DataFrame({"codice": cod, "data": g["data"], "close": close}),
            feat,
        ], axis=1)
        righe["y"] = (prossimo > close).astype(float)
        righe["ret_next_bps"] = (prossimo / close - 1.0) * 10000.0
        righe["gap_giorni"] = (g["data"].shift(-1) - g["data"]).dt.days
        pezzi.append(righe.iloc[AVVIO_GIORNI:])

    ds = pd.concat(pezzi, ignore_index=True).sort_values(["data", "codice"]).reset_index(drop=True)
    ds = ds.replace([np.inf, -np.inf], np.nan)
    ds = ds.dropna(subset=["y", "ret_next_bps"]).copy()
    ds["y"] = ds["y"].astype(int)

    macro = macro.sort_values("pubb").reset_index(drop=True)
    ds = pd.merge_asof(
        ds.sort_values("data"), macro, left_on="data", right_on="pubb",
        direction="backward", allow_exact_matches=False,
    ).drop(columns=["pubb"])

    # niente zeri al posto delle macro mancanti: si scartano le sedute scoperte
    ds = ds.dropna(subset=COLONNE_MACRO)

    tecniche = [f for f in FEATURE_GIORNALIERO if f not in COLONNE_MACRO]
    ds[tecniche] = ds[tecniche].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return ds[["data", "codice", "close"] + FEATURE_GIORNALIERO
              + ["y", "ret_next_bps", "gap_giorni"]].reset_index(drop=True)


def dividi_train_validation(ds: pd.DataFrame, train_fino: str, validation_da: str,
                            embargo_giorni: int = 1) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Taglio per tempo con embargo di 1 riga per codice.

    L'etichetta di una riga e' il close del giorno dopo: senza embargo l'ultimo giorno di
    train (es. 2022-12-30) userebbe il close del 2023-01-02, che e' fuori dal train.
    Un ``validation_da`` non successivo a ``train_fino`` e' un errore (partizioni sovrapposte).
    """
    date_train = pd.to_datetime(train_fino)
    date_val = pd.to_datetime(validation_da)
    if date_val <= date_train:
        raise ValueError(f"validation_da ({validation_da}) deve venire dopo train_fino ({train_fino})")
    train = ds[ds["data"] <= date_train].copy()
    validate = ds[ds["data"] >= date_val].copy()
    if embargo_giorni:
        train = train.sort_values(["codice", "data"])
        ordine = train.groupby("codice")["data"].rank(method="first", ascending=False)
        train = train[ordine > embargo_giorni]
    return train.reset_index(drop=True), validate.reset_index(drop=True)
