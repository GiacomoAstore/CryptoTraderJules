"""Verifica indipendente di signal_engine/market_data.py contro i file zip Binance.

Non usa ne' il repository ne' i caricatori del progetto: legge gli zip con un
proprio lettore, ricostruisce le candele 60m e ricalcola gli indicatori con
formule scritte a parte (pandas).  Confronta poi tutto con quello che la
classe restituisce dal DB.

    python scripts/verifica_repository_db.py                # 17 coppie x 2 mesi (60m) + indicatori
    python scripts/verifica_repository_db.py --mesi 2025-09 2026-11

Uscita: tabella per controllo, verdetto PASS/FAIL e scarto massimo.
"""
from __future__ import annotations

import argparse
import csv
import io
import sys
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from market_data import MarketDataRepository  # noqa: E402

ZIP_DIR = ROOT / "data" / "market" / "1m"
STEP = 3_600_000


# ---------------------------------------------------- lettore zip (indipendente)


def _ts_ms(valore: str) -> int:
    t = int(valore)
    return t // 1000 if t > 10 ** 15 else t


def barre_da_zip(simbolo: str, mese: str) -> list[dict]:
    """Candele 60m di un mese Binance Vision lette come testo, senza pandas."""
    percorso = ZIP_DIR / f"{simbolo}USDT" / f"{simbolo}USDT-1m-{mese}.zip"
    barre: dict[int, list[float]] = {}
    with zipfile.ZipFile(percorso) as z:
        with z.open(z.namelist()[0]) as fh:
            for row in csv.reader(io.TextIOWrapper(fh, encoding="utf-8")):
                b = _ts_ms(row[0]) // STEP
                o, h, l, c, v = map(float, row[1:6])
                if b not in barre:
                    barre[b] = [o, h, l, c, v]
                else:
                    x = barre[b]
                    x[1] = max(x[1], h)
                    x[2] = min(x[2], l)
                    x[3] = c
                    x[4] += v
    return [{"ts": b * STEP, "open": x[0], "high": x[1], "low": x[2], "close": x[3], "volume": x[4]}
            for b, x in sorted(barre.items())]


# -------------------------------------------- indicatori (formule a parte, numpy/pandas)


def _rsi_wilder(closes: np.ndarray, periodo: int = 14) -> np.ndarray:
    """RSI di Wilder: media semplice dei primi 14 scarti, poi smorzamento ricorsivo."""
    n = len(closes)
    out = np.full(n, np.nan)
    if n < periodo + 1:
        return out
    delta = np.diff(closes)
    guadagni = np.clip(delta, 0.0, None)
    perdite = np.clip(-delta, 0.0, None)
    ag = guadagni[:periodo].mean()
    al = perdite[:periodo].mean()
    out[periodo] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(periodo, n - 1):
        ag = (ag * (periodo - 1) + guadagni[i]) / periodo
        al = (al * (periodo - 1) + perdite[i]) / periodo
        out[i + 1] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def _wilder_medio(x: np.ndarray, periodo: int) -> np.ndarray:
    """Media di Wilder: media semplice dei primi `periodo` valori, poi ricorsione."""
    n = len(x)
    out = np.full(n, np.nan)
    if n <= periodo:
        return out
    s = x[1:periodo + 1].mean()
    out[periodo] = s
    for i in range(periodo + 1, n):
        s = (s * (periodo - 1) + x[i]) / periodo
        out[i] = s
    return out


def _true_range(alto: np.ndarray, basso: np.ndarray, chiusura: np.ndarray) -> np.ndarray:
    tr = np.zeros(len(chiusura))
    for i in range(1, len(chiusura)):
        tr[i] = max(alto[i] - basso[i], abs(alto[i] - chiusura[i - 1]), abs(basso[i] - chiusura[i - 1]))
    return tr


def _atr_wilder(alto: np.ndarray, basso: np.ndarray, chiusura: np.ndarray, periodo: int = 14) -> np.ndarray:
    return _wilder_medio(_true_range(alto, basso, chiusura), periodo)


def _adx_wilder(alto: np.ndarray, basso: np.ndarray, chiusura: np.ndarray, periodo: int = 14) -> dict[str, np.ndarray]:
    n = len(chiusura)
    tr = _true_range(alto, basso, chiusura)
    pdm = np.zeros(n)
    ndm = np.zeros(n)
    for i in range(1, n):
        su, giu = alto[i] - alto[i - 1], basso[i - 1] - basso[i]
        pdm[i] = su if (su > giu and su > 0) else 0.0
        ndm[i] = giu if (giu > su and giu > 0) else 0.0
    str_ = _wilder_medio(tr, periodo)
    spdm = _wilder_medio(pdm, periodo)
    sndm = _wilder_medio(ndm, periodo)
    with np.errstate(divide="ignore", invalid="ignore"):
        pdi = 100.0 * spdm / str_
        ndi = 100.0 * sndm / str_
        dx = 100.0 * np.abs(pdi - ndi) / (pdi + ndi)
    adx = np.full(n, np.nan)
    validi = np.where(~np.isnan(dx))[0]
    if len(validi) >= periodo and validi[0] + periodo <= n:
        primo = int(validi[0])
        adx[primo + periodo - 1] = dx[primo:primo + periodo].mean()
        for i in range(primo + periodo, n):
            adx[i] = (adx[i - 1] * (periodo - 1) + dx[i]) / periodo if not np.isnan(dx[i]) else adx[i]
    return {"adx": adx, "pdi": pdi, "ndi": ndi, "dx": dx}


def _ema_progetto(closes: np.ndarray, periodo: int) -> np.ndarray:
    """EMA seminata con la media dei primi `periodo` valori (come ml_filter.features)."""
    out = np.full(len(closes), np.nan)
    k = 2.0 / (periodo + 1)
    prev = closes[:periodo].mean()
    out[periodo - 1] = prev
    for i in range(periodo, len(closes)):
        prev = (closes[i] - prev) * k + prev
        out[i] = prev
    return out


def _rotolo_min_max(serie: np.ndarray, finestra: int) -> tuple[np.ndarray, np.ndarray]:
    minimo = np.full(len(serie), np.nan)
    massimo = np.full(len(serie), np.nan)
    for i in range(finestra - 1, len(serie)):
        finestra_valori = serie[i - finestra + 1:i + 1]
        if np.isnan(finestra_valori).any():
            continue
        minimo[i], massimo[i] = finestra_valori.min(), finestra_valori.max()
    return minimo, massimo


def indicatori_attesi(barre: list[dict]) -> dict[str, pd.DataFrame]:
    df = pd.DataFrame(barre)
    close = df["close"].to_numpy(float)
    alto = df["high"].to_numpy(float)
    basso = df["low"].to_numpy(float)
    n = len(close)

    rsi = _rsi_wilder(close, 14)

    serie_close = pd.Series(close)
    media = serie_close.rolling(20, min_periods=20).mean()
    sd = serie_close.rolling(20, min_periods=20).std(ddof=0)
    sup, inf = media + 2 * sd, media - 2 * sd
    boll = pd.DataFrame({"upper": sup, "middle": media, "lower": inf,
                         "bb_pos": (serie_close - inf) / (sup - inf),
                         "bb_width_pct": (sup - inf) / media * 100.0})

    minimo_rsi, massimo_rsi = _rotolo_min_max(rsi, 14)
    with np.errstate(divide="ignore", invalid="ignore"):
        grezzo = np.where(massimo_rsi == minimo_rsi, 0.0,
                          (rsi - minimo_rsi) / (massimo_rsi - minimo_rsi) * 100.0)
    grezzo[np.isnan(rsi) | np.isnan(minimo_rsi)] = np.nan
    grezzo_s = pd.Series(grezzo)
    k = grezzo_s.rolling(3, min_periods=3).mean()
    stoch = pd.DataFrame({"k": k, "d": k.rolling(3, min_periods=3).mean()})

    atr = _atr_wilder(alto, basso, close, 14)
    atr_df = pd.DataFrame({"atr": atr, "atr_pct": atr / close * 100.0})
    adx = pd.DataFrame(_adx_wilder(alto, basso, close, 14))

    rapida = _ema_progetto(close, 5)
    lenta = _ema_progetto(close, 13)
    with np.errstate(invalid="ignore", divide="ignore"):
        ema = pd.DataFrame({
            "ema_fast": rapida, "ema_slow": lenta,
            "ema_diff_pct": (lenta - rapida) / close * 100.0,
            "trend": (rapida > lenta).astype(float),
            "slope_fast_pct": (rapida - np.roll(rapida, 1)) / close * 100.0,
            "slope_slow_pct": (lenta - np.roll(lenta, 1)) / close * 100.0,
        })
    ema.loc[0, ["slope_fast_pct", "slope_slow_pct"]] = np.nan
    ema.loc[np.isnan(lenta), ["ema_diff_pct", "trend", "slope_fast_pct", "slope_slow_pct"]] = np.nan

    rend = pd.DataFrame({"ret_1": (serie_close / serie_close.shift(1) - 1.0) * 100.0,
                         "ret_5": (serie_close / serie_close.shift(5) - 1.0) * 100.0})

    return {"rsi": pd.DataFrame({"rsi": rsi}), "bollinger": boll,
            "stoch_rsi": stoch, "atr": atr_df, "adx": adx, "ema": ema, "rendimenti": rend}


# ------------------------------------------------------------------- confronti


def confronta_righe(attese: list[dict], trovate: list[dict], colonne: list[str]) -> dict:
    """Confronto allineato sui ts: righe mancanti, in piu' o con valori diversi."""
    per_ts = {r["ts"]: r for r in trovate}
    mancanti = [a["ts"] for a in attese if a["ts"] not in per_ts]
    scarto = 0.0
    diversi: list[tuple[int, str, float, float]] = []
    for a in attese:
        r = per_ts.get(a["ts"])
        if r is None:
            continue
        for c in colonne:
            va, vr = float(a[c]), float(r[c])
            d = abs(va - vr) / max(1.0, abs(va))
            scarto = max(scarto, d)
            if d > 1e-9:
                diversi.append((a["ts"], c, va, vr))
    return {"attese": len(attese), "trovate": len(trovate), "mancanti": len(mancanti),
            "diversi": len(diversi), "scarto": scarto, "esempi": diversi[:3]}


def main() -> int:
    ap = argparse.ArgumentParser(description="Verifica indipendente del repository DB contro gli zip")
    ap.add_argument("--mesi", nargs=2, default=["2025-09", "2026-11"],
                    help="due mesi (AAAA-MM) da ricontrollare")
    ap.add_argument("--indicatori", default="BTC", help="coppia per il controllo degli indicatori")
    args = ap.parse_args()

    esiti: list[tuple[str, bool, str]] = []
    with MarketDataRepository() as repo:
        simboli = repo.simboli(1)
        print(f"coppie nel DB: {len(simboli)} -> {', '.join(simboli)}")

        # 1) candele 60m: zip contro DB, tutte le coppie x 2 mesi
        peggiore = 0.0
        for mese in args.mesi:
            inizio = datetime.strptime(mese + "-01", "%Y-%m-%d")
            fine = (inizio.replace(day=28) + timedelta(days=5)).replace(day=1)
            campione = [s for s in simboli if (ZIP_DIR / f"{s}USDT" / f"{s}USDT-1m-{mese}.zip").is_file()]
            tot_zip = tot_db = 0
            ts_diversi = 0
            for s in campione:
                attese = barre_da_zip(s, mese)
                trovate = repo.barre([s], 60, inizio, fine).get(s, [])
                tot_zip += len(attese)
                tot_db += len(trovate)
                if len(attese) != len(trovate):
                    esiti.append((f"60m {mese} {s}", False, f"{len(attese)} zip vs {len(trovate)} db"))
                    continue
                for a, b in zip(attese, trovate):
                    if a["ts"] != b["ts"]:
                        ts_diversi += 1
                        continue
                    for c in ("open", "high", "low", "close", "volume"):
                        peggiore = max(peggiore, abs(a[c] - float(b[c])) / max(1.0, abs(a[c])))
            esiti.append((f"60m {mese}: {len(campione)} coppie, {tot_zip} barre zip = {tot_db} db",
                          ts_diversi == 0 and tot_zip == tot_db,
                          f"ts diversi {ts_diversi}, scarto massimo {peggiore:.2e}"))

        # 2) indicatori: zip contro DB sulla coppia scelta, primo mese intero
        mese = args.mesi[0]
        inizio = datetime.strptime(mese + "-01", "%Y-%m-%d")
        fine = (inizio.replace(day=28) + timedelta(days=5)).replace(day=1)
        barre = barre_da_zip(args.indicatori, mese)
        attesi = indicatori_attesi(barre)
        df = pd.DataFrame(barre)
        for nome, tabella in attesi.items():
            trovate = getattr(repo, nome)([args.indicatori], 60, start=inizio, end=fine).get(args.indicatori, [])
            colonne = list(tabella.columns)
            pulita = tabella.dropna(subset=colonne, how="any")
            righe_attese = [{"ts": int(df["ts"].iloc[i]), **{c: float(pulita[c].iloc[j])
                                                               for c in colonne}}
                            for j, i in enumerate(pulita.index)]
            esito = confronta_righe(righe_attese, trovate, colonne)
            ok = esito["mancanti"] == 0 and len(righe_attese) == esito["trovate"] and esito["diversi"] == 0
            esiti.append((f"{nome} {args.indicatori} {mese}: {esito['attese']} righe",
                          ok, f"trovate {esito['trovate']}, mancanti {esito['mancanti']}, "
                              f"diversi {esito['diversi']}, scarto {esito['scarto']:.2e}"))

        # 3) giornaliere binance = aggregato dei minuti (7 coppie, 3 giorni a testa)
        for s in ("APT", "TRX", "XLM"):
            giorni = repo.giornaliere([s], "2022-06-01", "2022-06-04").get(s, []) or \
                     repo.giornaliere([s], "2023-10-01", "2023-10-04").get(s, [])
            minuti = repo.barre([s], 1, "2022-06-01", "2022-06-04").get(s, []) or \
                     repo.barre([s], 1, "2023-10-01", "2023-10-04").get(s, [])
            ok = bool(giorni) and len(minuti) == 1440 * len(giorni)
            dettaglio = "nessun dato"
            if ok:
                quote = 0.0
                for g in giorni:
                    dello = [m for m in minuti if g["ts"] <= m["ts"] < g["ts"] + 86_400_000]
                    if len(dello) != 1440:
                        ok = False
                        break
                    quote = max(quote, abs(float(g["open"]) - float(dello[0]["open"])),
                                abs(float(g["close"]) - float(dello[-1]["close"])),
                                abs(float(g["high"]) - max(float(m["high"]) for m in dello)),
                                abs(float(g["low"]) - min(float(m["low"]) for m in dello)),
                                abs(float(g["volume"]) - sum(float(m["volume"]) for m in dello)))
                dettaglio = f"{len(giorni)} giorni, scarto massimo {quote:.2e}"
            esiti.append((f"giornaliere {s} = aggregato minuti", ok, dettaglio))

    larghezza = max(len(n) for n, _, _ in esiti) + 2
    print()
    for nome, ok, dettaglio in esiti:
        print(f"{'PASS' if ok else 'FAIL'}  {nome:<{larghezza}} {dettaglio}")
    falliti = sum(1 for _, ok, _ in esiti if not ok)
    print(f"\n{'PASS' if falliti == 0 else 'FAIL'}: {len(esiti) - falliti}/{len(esiti)} controlli superati")
    return 0 if falliti == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
