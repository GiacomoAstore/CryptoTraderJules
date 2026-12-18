"""Accesso ai dati di mercato dal data base MySQL ``finance_mysql`` (schema FINANCE).

Tutti i dati arrivano dal DB: nessun file zip, nessuna chiamata di rete.

    candele 1 minuto ....... FINANCE.ASSET_VALORI_MINUTO  (17 coppie Binance, 8 mesi sparsi)
    candele da N minuti .... aggregati dai minuti (15m, 60m, 4h, ...)
    candele giornaliere .... FINANCE.ASSET_VALORI         (investing + binance)
    candele 3 giorni ....... aggregati dalle giornaliere

Gli asset sono **dinamici**: ogni metodo accetta ``simboli=None`` (tutti i codici
che hanno dati nel periodo richiesto, decisi con una query) oppure una lista
esplicita come ``["BTC", "ETH"]``.

Un metodo per funzione, ognuno restituisce *tutte* le colonne che sa produrre,
per ogni asset: ``{codice: [righe]}`` ordinate per tempo, mai interpolate.

    simboli()  copertura()  blocchi()  lacune()
    barre_1m()  barre()  giornaliere()  chiusure()
    rsi()  bollinger()  stoch_rsi()  adx()  atr()  ema()  rendimenti()
    caratteristiche()      (le 28 colonne del filtro RF, riuso di ml_filter)

Formule (stesse della ricerca su Bitcoin a più orizzonti):

    rsi             RSI di Wilder a 14 periodi                          0..100
    bollinger       bande 20 periodi, 2 scarti; bb_pos = (c - inf)/larghezza   0..1
                    bb_width_pct = (sup - inf) / media * 100           %
    stoch_rsi       stoch(RSI 14, 14) %K lisciato a 3, %D = media 3 di %K   0..100
    adx             ADX di Wilder a 14 periodi, con +DI / -DI           0..100
    atr             ATR di Wilder a 14 periodi (in prezzo) e atr_pct     %
    ema             EMA(5) ed EMA(13): ema_diff_pct = (lenta - rapida) / c * 100
                    trend = 1 se rapida > lenta; pendici in % del prezzo
    rendimenti      ret_1, ret_5 = (c / c di k periodi prima - 1) * 100  %

Confini comuni: periodo semiaperto ``[start, end)`` in UTC; ``minuti`` sceglie
l'orizzonte (15, 60, 240 per i minuti; 1440 = giornaliere; 4320 = 3 giorni);
le barre da N minuti sono solo bucket *completi* (N minuti esatti) allineati
all'epoca UTC; nessun valore prima del periodo chiesto ne' dopo (niente sguardo
in avanti).  Gli indicatori scaldano la storia dall'inizio del blocco contiguo
che contiene ``start``: il primo tratto del blocco non ha ancora valore e le sue
righe non compaiono.

Connessione: ``dsn`` o variabile d'ambiente ``FINANCE_DB_DSN``
(``mysql://utente:parola@host:porta/FINANCE``).  Il driver ``PyMySQL`` viene
caricato solo alla prima connessione.

Uso rapido::

    from market_data import MarketDataRepository

    repo = MarketDataRepository()                      # legge FINANCE_DB_DSN
    h1 = repo.barre(minuti=60, start="2025-09-01", end="2025-10-01")
    rsi = repo.rsi(minuti=240, start="2025-09-01", end="2025-10-01")
    pos = repo.bollinger(minuti=240)["BTC"]            # righe {ts, upper, ...}

    python signal_engine/market_data.py rsi BTC 60 2025-09-01 2025-09-02
"""
from __future__ import annotations

import bisect
import os
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Callable, Iterable, Sequence
from urllib.parse import unquote, urlsplit

try:  # il driver serve solo a chi apre una connessione
    import pymysql
    from pymysql.cursors import Cursor, SSCursor
except ImportError:  # pragma: no cover
    pymysql = None
    Cursor = SSCursor = None  # type: ignore[assignment]

EPOCA = datetime(1970, 1, 1)
GIORNO_MS = 86_400_000
MINUTI_GIORNO = 1440

#: timeframe giornalieri ammessi (minuti) -> 1 giorno, 3 giorni
GIORNI_AMMESSI = (1440, 4320)
#: dopo quanti giorni di buco una serie giornaliera riparte (festivi: 1-3 giorni)
TOLERANZA_GIORNI = 8

#: orizzonti della "tabella proposta" (minuti -> etichetta della colonna)
ORIZZONTI_PROPOSTA: tuple[tuple[int, str], ...] = ((60, "1h"), (240, "4h"), (1440, "1d"), (4320, "3d"))
#: le nove funzioni della tabella proposta, uguali per ogni orizzonte
COLONNE_PROPOSTA: tuple[str, ...] = ("bb_pos", "bb_width_pct", "rsi_14", "stoch_k", "stoch_d",
                                     "adx_14", "ema_diff_pct", "trend", "ret_1")
#: EMA della colonna ema_diff_pct / trend (stesse del filtro per regime)
EMA_RAPIDA, EMA_LENTA = 5, 13
#: durata di una barra oraria (ms): le righe della tabella proposta sono candele 60m
ORA_MS = 3_600_000


# ---------------------------------------------------------------- utilita' tempo


def _dt(valore: Any) -> datetime | None:
    """datetime UTC-naive da str ('2025-09-01', '2025-09-01 12:00', '2025-09'), date o datetime."""
    if valore is None:
        return None
    if isinstance(valore, datetime):
        return valore.replace(tzinfo=None)
    if isinstance(valore, date):
        return datetime(valore.year, valore.month, valore.day)
    testo = str(valore).strip().replace("T", " ")
    for formato in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%Y-%m"):
        try:
            return datetime.strptime(testo, formato)
        except ValueError:
            continue
    raise ValueError(f"data non riconosciuta: {valore!r}")


def _ms(quando: datetime) -> int:
    """Millisecondi dall'epoca (UTC), come i ts delle righe."""
    return (quando - EPOCA).days * GIORNO_MS + (
        quando.hour * 3600 + quando.minute * 60 + quando.second
    ) * 1000 + quando.microsecond // 1000


def _da_ms(ts: int) -> datetime:
    return EPOCA + timedelta(milliseconds=int(ts))


def _num(valore: Any) -> float | None:
    return None if valore is None else float(valore)


# ------------------------------------------------------------ indicatori (serie)


def _serie_rsi(closes: Sequence[float], periodo: int = 14) -> list[float | None]:
    """RSI di Wilder: primo valore all'indice `periodo`."""
    out: list[float | None] = [None] * len(closes)
    if len(closes) < periodo + 1:
        return out
    guadagni = perdite = 0.0
    for i in range(1, periodo + 1):
        d = closes[i] - closes[i - 1]
        guadagni += max(d, 0.0)
        perdite += max(-d, 0.0)
    ag, al = guadagni / periodo, perdite / periodo
    out[periodo] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    for i in range(periodo + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (periodo - 1) + max(d, 0.0)) / periodo
        al = (al * (periodo - 1) + max(-d, 0.0)) / periodo
        out[i] = 100.0 if al == 0 else 100.0 - 100.0 / (1.0 + ag / al)
    return out


def _serie_bollinger(closes: Sequence[float], periodo: int = 20, scarto: float = 2.0,
                     ) -> dict[str, list[float | None]]:
    n = len(closes)
    sup: list[float | None] = [None] * n
    med: list[float | None] = [None] * n
    inf: list[float | None] = [None] * n
    pos: list[float | None] = [None] * n
    amp: list[float | None] = [None] * n
    for i in range(periodo - 1, n):
        finestra = closes[i - periodo + 1: i + 1]
        m = sum(finestra) / periodo
        var = sum((c - m) ** 2 for c in finestra) / periodo
        sd = var ** 0.5
        u, l = m + scarto * sd, m - scarto * sd
        med[i], sup[i], inf[i] = m, u, l
        pos[i] = (closes[i] - l) / (u - l) if u > l else 0.5
        amp[i] = (u - l) / m * 100.0 if m != 0 else None
    return {"upper": sup, "middle": med, "lower": inf, "bb_pos": pos, "bb_width_pct": amp}


def _media_mobile(valori: Sequence[float | None], n: int) -> list[float | None]:
    out: list[float | None] = [None] * len(valori)
    for i in range(n - 1, len(valori)):
        finestra = valori[i - n + 1: i + 1]
        if any(v is None for v in finestra):
            continue
        out[i] = sum(finestra) / n  # type: ignore[arg-type]
    return out


def _serie_stoch_rsi(rsi: Sequence[float | None], periodo: int = 14, k_smooth: int = 3,
                     d_smooth: int = 3) -> dict[str, list[float | None]]:
    n = len(rsi)
    grezzo: list[float | None] = [None] * n
    for i in range(periodo - 1, n):
        finestra = rsi[i - periodo + 1: i + 1]
        if any(v is None for v in finestra):
            continue
        basso, alto = min(finestra), max(finestra)  # type: ignore[type-var]
        grezzo[i] = 0.0 if alto == basso else (rsi[i] - basso) / (alto - basso) * 100.0  # type: ignore[operator]
    k = _media_mobile(grezzo, k_smooth)
    return {"k": k, "d": _media_mobile(k, d_smooth)}


def _massima_corrente_dm(highs: Sequence[float], lows: Sequence[float]) -> tuple[list[float], list[float]]:
    n = len(highs)
    pdm = [0.0] * n
    ndm = [0.0] * n
    for i in range(1, n):
        su, giu = highs[i] - highs[i - 1], lows[i - 1] - lows[i]
        pdm[i] = su if (su > giu and su > 0) else 0.0
        ndm[i] = giu if (giu > su and giu > 0) else 0.0
    return pdm, ndm


def _serie_adx(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
               periodo: int = 14) -> dict[str, list[float | None]]:
    n = len(closes)
    tr: list[float] = [0.0] * n
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    pdm, ndm = _massima_corrente_dm(highs, lows)

    def wilder(x: Sequence[float]) -> list[float | None]:
        out: list[float | None] = [None] * n
        if n <= periodo:
            return out
        s = sum(x[1:periodo + 1])
        out[periodo] = s
        for i in range(periodo + 1, n):
            s = s - s / periodo + x[i]
            out[i] = s
        return out

    st, sp, sn = wilder(tr), wilder(pdm), wilder(ndm)
    pdi: list[float | None] = [None] * n
    ndi: list[float | None] = [None] * n
    dx: list[float | None] = [None] * n
    for i in range(periodo, n):
        if st[i] and st[i] > 0:
            pdi[i] = 100.0 * sp[i] / st[i]  # type: ignore[operator]
            ndi[i] = 100.0 * sn[i] / st[i]  # type: ignore[operator]
            if pdi[i] + ndi[i] > 0:
                dx[i] = 100.0 * abs(pdi[i] - ndi[i]) / (pdi[i] + ndi[i])  # type: ignore[operator]
    adx: list[float | None] = [None] * n
    validi = [i for i in range(n) if dx[i] is not None]
    if validi:
        primo = validi[0]
        if primo + periodo - 1 < n and all(dx[i] is not None for i in range(primo, primo + periodo)):
            adx[primo + periodo - 1] = sum(dx[primo:primo + periodo]) / periodo  # type: ignore[arg-type]
            for i in range(primo + periodo, n):
                if dx[i] is None or adx[i - 1] is None:
                    continue
                adx[i] = (adx[i - 1] * (periodo - 1) + dx[i]) / periodo  # type: ignore[operator]
    return {"adx": adx, "pdi": pdi, "ndi": ndi, "dx": dx}


def _serie_atr(highs: Sequence[float], lows: Sequence[float], closes: Sequence[float],
               periodo: int = 14) -> list[float | None]:
    n = len(closes)
    out: list[float | None] = [None] * n
    if n <= periodo:
        return out
    tr = [0.0] * n
    for i in range(1, n):
        tr[i] = max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]), abs(lows[i] - closes[i - 1]))
    out[periodo] = sum(tr[1:periodo + 1]) / periodo
    for i in range(periodo + 1, n):
        out[i] = (out[i - 1] * (periodo - 1) + tr[i]) / periodo  # type: ignore[operator]
    return out


def _serie_ema(valori: Sequence[float], periodo: int) -> list[float | None]:
    """EMA seminata con la media dei primi `periodo` valori (come ml_filter.features)."""
    out: list[float | None] = [None] * len(valori)
    if periodo <= 0 or len(valori) < periodo:
        return out
    k = 2.0 / (periodo + 1)
    prev = sum(valori[:periodo]) / periodo
    out[periodo - 1] = prev
    for i in range(periodo, len(valori)):
        prev = (valori[i] - prev) * k + prev
        out[i] = prev
    return out


def _serie_rendimenti(closes: Sequence[float], periodi: Iterable[int]) -> dict[str, list[float | None]]:
    out: dict[str, list[float | None]] = {}
    for k in periodi:
        serie: list[float | None] = [None] * len(closes)
        for i in range(k, len(closes)):
            if closes[i - k]:
                serie[i] = (closes[i] / closes[i - k] - 1.0) * 100.0
        out[f"ret_{k}"] = serie
    return out


# ------------------------------------------------------ aggregazioni di candele


def _aggrega_giorni(righe: Sequence[dict], giorni: int) -> list[dict]:
    """Aggrega righe giornaliere in bucket da `giorni` giorni allineati all'epoca."""
    out: list[dict] = []
    corrente: dict | None = None
    bucket = None
    for r in righe:
        b = (int(r["ts"]) // GIORNO_MS) // giorni
        if bucket != b:
            if corrente is not None:
                out.append(corrente)
            bucket = b
            corrente = {"ts": b * giorni * GIORNO_MS, "open": r["open"], "high": r["high"],
                        "low": r["low"], "close": r["close"], "volume": r["volume"], "n_giorni": 1}
        else:
            corrente["high"] = max(corrente["high"], r["high"])
            corrente["low"] = min(corrente["low"], r["low"])
            corrente["close"] = r["close"]
            if r.get("volume") is not None:
                corrente["volume"] = (corrente["volume"] or 0) + r["volume"]
            corrente["n_giorni"] += 1
    if corrente is not None:
        out.append(corrente)
    return out


def _spezza_blocchi(barre: Sequence[dict], passo_ms: int, tolleranza_ms: int | None = None) -> list[list[dict]]:
    """Divide una serie in blocchi contigui: un buco maggiore di `tolleranza_ms` apre un blocco."""
    if not barre:
        return []
    tolleranza = passo_ms if tolleranza_ms is None else tolleranza_ms
    blocchi: list[list[dict]] = [[barre[0]]]
    for prev, cur in zip(barre, barre[1:]):
        if int(cur["ts"]) - int(prev["ts"]) > tolleranza:
            blocchi.append([cur])
        else:
            blocchi[-1].append(cur)
    return blocchi


class MarketDataRepository:
    """Dati di mercato dal DB FINANCE: candele, indicatori e caratteristiche per asset dinamici."""

    def __init__(self, dsn: str | None = None):
        self._dsn = dsn or os.environ.get("FINANCE_DB_DSN") or _dsn_da_dotenv()
        if not self._dsn:
            raise RuntimeError(
                "FINANCE_DB_DSN assente: impostala nel .env o nell'ambiente, "
                "formato mysql://utente:parola@host:porta/FINANCE"
            )
        self._conn: Any = None
        self._inizi_blocchi: dict[tuple[str, date], datetime] = {}

    # ------------------------------------------------------------- connessione

    def __enter__(self) -> "MarketDataRepository":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.chiudi()

    def chiudi(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            finally:
                self._conn = None

    def _connetti(self) -> Any:
        if pymysql is None:  # pragma: no cover
            raise RuntimeError("PyMySQL non installato: python -m pip install PyMySQL")
        parti = urlsplit(self._dsn)
        if parti.scheme not in ("mysql", "mariadb"):
            raise ValueError(f"DSN non valido (serve mysql://...): {parti.scheme!r}")
        conn = pymysql.connect(
            host=parti.hostname or "127.0.0.1",
            port=parti.port or 3306,
            user=unquote(parti.username or ""),
            password=unquote(parti.password or ""),
            database=parti.path.lstrip("/"),
            charset="utf8mb4",
            autocommit=True,
        )
        with conn.cursor() as cur:
            cur.execute("SET time_zone = '+00:00'")
        return conn

    def _cursore(self, streaming: bool = False) -> Any:
        if self._conn is None:
            self._conn = self._connetti()
        return self._conn.cursor(SSCursor if streaming else Cursor)

    def _query(self, sql: str, parametri: Sequence[Any] = ()) -> list[tuple]:
        with self._cursore() as cur:
            cur.execute(sql, parametri)
            return list(cur.fetchall())

    # ------------------------------------------------------------------ asset

    def simboli(self, minuti: int = 1, start: Any = None, end: Any = None,
                fonte: str | None = None) -> list[str]:
        """Codici che hanno dati nel periodo richiesto (minuti) o giornaliere con prezzi.

        ``fonte`` filtra le giornaliere per sorgente (es. ``"investing"``: i mercati;
        ``"apifred"``: le macro; ``"binance"``: i giorni ricavati dai minuti).
        """
        parametri: list[Any] = []
        if int(minuti) >= MINUTI_GIORNO:
            sql = ("SELECT DISTINCT codice FROM FINANCE.ASSET_VALORI"
                   " WHERE apertura IS NOT NULL AND chiusura IS NOT NULL")
            if fonte is not None:
                sql += " AND fonte = %s"
                parametri.append(fonte)
        else:
            sql = "SELECT DISTINCT codice FROM FINANCE.ASSET_VALORI_MINUTO WHERE 1 = 1"
        inizio, fine = _dt(start), _dt(end)
        if inizio is not None:
            sql += " AND data >= %s"
            parametri.append(inizio)
        if fine is not None:
            sql += " AND data < %s"
            parametri.append(fine)
        sql += " ORDER BY codice"
        return [r[0] for r in self._query(sql, parametri)]

    def _risolvi(self, simboli: str | Iterable[str] | None, minuti: int,
                 start: Any, end: Any) -> list[str]:
        if simboli is None:
            return self.simboli(minuti, start, end)
        if isinstance(simboli, str):
            return [simboli]
        return [str(s) for s in simboli]

    def copertura(self, simboli: str | Iterable[str] | None = None, minuti: int = 1,
                  ) -> dict[str, dict]:
        """Primo e ultimo ts (ms) e numero di righe per codice."""
        codici = self._risolvi(simboli, minuti, None, None)
        if not codici:
            return {}
        if int(minuti) >= MINUTI_GIORNO:
            sql = ("SELECT codice, COUNT(*), MIN(data), MAX(data) FROM FINANCE.ASSET_VALORI"
                   " WHERE apertura IS NOT NULL AND chiusura IS NOT NULL AND codice IN %s" % _segnaposto(codici))
        else:
            sql = ("SELECT codice, COUNT(*), MIN(data), MAX(data) FROM FINANCE.ASSET_VALORI_MINUTO"
                   " WHERE codice IN %s" % _segnaposto(codici))
        out: dict[str, dict] = {}
        for cod, n, primo, ultimo in self._query(sql, list(codici)):
            out[cod] = {"righe": int(n), "dal": _ms(primo), "al": _ms(ultimo)}
        return out

    def blocchi(self, simboli: str | Iterable[str] | None = None, minuti: int = 1,
                ) -> dict[str, list[tuple[int, int]]]:
        """Blocchi contigui di barre per codice: lista di (ts inizio, ts fine) in ms."""
        codici = self._risolvi(simboli, minuti, None, None)
        if not codici:
            return {}
        passo = int(minuti) * 60_000
        if int(minuti) >= MINUTI_GIORNO:
            tabella, filtro = "FINANCE.ASSET_VALORI", " AND apertura IS NOT NULL AND chiusura IS NOT NULL"
        else:
            tabella, filtro = "FINANCE.ASSET_VALORI_MINUTO", ""
        seconde = passo // 1000
        sql = f"""
            WITH g AS (
                SELECT codice, FLOOR(UNIX_TIMESTAMP(data) / %s) AS b
                FROM {tabella}
                WHERE codice IN {_segnaposto(codici)}{filtro}
            ),
            y AS (
                SELECT codice, b,
                       CASE WHEN LAG(b) OVER (PARTITION BY codice ORDER BY b) IS NULL
                                  OR b - LAG(b) OVER (PARTITION BY codice ORDER BY b) > 1
                            THEN 1 ELSE 0 END AS flag
                FROM g
            ),
            z AS (
                SELECT codice, b, SUM(flag) OVER (PARTITION BY codice ORDER BY b) AS grp FROM y
            )
            SELECT codice, MIN(b) AS inizio, MAX(b) AS fine
            FROM z GROUP BY codice, grp ORDER BY codice, inizio
        """
        parametri: list[Any] = [seconde, *codici]
        out: dict[str, list[tuple[int, int]]] = {}
        for cod, inizio_b, fine_b in self._query(sql, parametri):
            out.setdefault(cod, []).append((int(inizio_b) * passo, (int(fine_b) + 1) * passo - 1))
        return out

    def lacune(self, simboli: str | Iterable[str] | None = None, minuti: int = 1,
               start: Any = None, end: Any = None) -> dict[str, list[tuple[int, int]]]:
        """Bucket mancanti dentro il periodo: lista di (ts primo mancante, ts ultimo mancante)."""
        codici = self._risolvi(simboli, minuti, start, end)
        if not codici:
            return {}
        passo = int(minuti) * 60_000
        if int(minuti) >= MINUTI_GIORNO:
            tabella, filtro = "FINANCE.ASSET_VALORI", " AND apertura IS NOT NULL AND chiusura IS NOT NULL"
        else:
            tabella, filtro = "FINANCE.ASSET_VALORI_MINUTO", ""
        sql = f"""
            WITH x AS (
                SELECT codice, FLOOR(UNIX_TIMESTAMP(data) / %s) AS b,
                       LAG(FLOOR(UNIX_TIMESTAMP(data) / %s)) OVER (PARTITION BY codice ORDER BY data) AS p
                FROM {tabella}
                WHERE codice IN {_segnaposto(codici)}{filtro}
            )
            SELECT codice, p + 1, b - 1 FROM x WHERE p IS NOT NULL AND b - p > 1 ORDER BY codice, p
        """
        parametri: list[Any] = [passo // 1000, passo // 1000, *codici]
        inizio = _ms(_dt(start)) if start is not None else None
        fine = _ms(_dt(end)) if end is not None else None
        out: dict[str, list[tuple[int, int]]] = {}
        for cod, da, a in self._query(sql, parametri):
            ts_da, ts_a = int(da) * passo, (int(a) + 1) * passo - 1
            if inizio is not None and ts_a < inizio:
                continue
            if fine is not None and ts_da >= fine:
                continue
            out.setdefault(cod, []).append((ts_da, ts_a))
        return out

    # ---------------------------------------------------------------- candele

    def barre_1m(self, simboli: str | Iterable[str] | None = None, start: Any = None,
                 end: Any = None) -> dict[str, list[dict]]:
        """Candele 1 minuto da ASSET_VALORI_MINUTO: ts, open, high, low, close, volume,
        volume_quote, trades, taker_buy_base, taker_buy_quote (Decimal)."""
        codici = self._risolvi(simboli, 1, start, end)
        inizio, fine = _dt(start), _dt(end)
        out: dict[str, list[dict]] = {}
        for cod in codici:
            sql = ("SELECT data, apertura, massimo, minimo, chiusura, volume, volume_quote,"
                   " numero_trade, volume_taker_base, volume_taker_quote"
                   " FROM FINANCE.ASSET_VALORI_MINUTO WHERE codice = %s")
            parametri: list[Any] = [cod]
            if inizio is not None:
                sql += " AND data >= %s"
                parametri.append(inizio)
            if fine is not None:
                sql += " AND data < %s"
                parametri.append(fine)
            sql += " ORDER BY data"
            righe: list[dict] = []
            cur = self._cursore(streaming=True)
            try:
                cur.execute(sql, parametri)
                while True:
                    blocco = cur.fetchmany(5000)
                    if not blocco:
                        break
                    for (data, ap, ma, mi, ch, vo, vq, nt, tb, tq) in blocco:
                        righe.append({"ts": _ms(data), "open": ap, "high": ma, "low": mi, "close": ch,
                                      "volume": vo, "volume_quote": vq, "trades": int(nt or 0),
                                      "taker_buy_base": tb, "taker_buy_quote": tq})
            finally:
                cur.close()
            out[cod] = righe
        return out

    def barre(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
              start: Any = None, end: Any = None) -> dict[str, list[dict]]:
        """Candele da `minuti` minuti (aggregate in SQL dai 1m): ts, open, high, low,
        close, volume, volume_quote, trades, taker_buy_base, taker_buy_quote, n_minuti.

        Solo bucket completi (esattamente `minuti` candele 1m), allineati all'epoca UTC.
        `minuti` = 1 -> barre_1m; 1440 -> giornaliere; 4320 -> 3 giorni.
        """
        minuti = int(minuti)
        if minuti == 1:
            return self.barre_1m(simboli, start, end)
        if minuti in GIORNI_AMMESSI:
            codici = self._risolvi(simboli, minuti, start, end)
            righe = self.giornaliere(codici, start, end)
            if minuti == MINUTI_GIORNO:
                return {c: [r for r in righe.get(c, []) if r["close"] is not None] for c in righe}
            return {c: _aggrega_giorni([r for r in righe.get(c, []) if r["close"] is not None], minuti // MINUTI_GIORNO)
                    for c in righe}
        if minuti > MINUTI_GIORNO:
            raise ValueError(f"minuti={minuti} non ammesso: oltre 1440 solo 4320 (3 giorni)")
        codici = self._risolvi(simboli, minuti, start, end)
        inizio, fine = _dt(start), _dt(end)
        passo = minuti * 60  # secondi
        out: dict[str, list[dict]] = {}
        for cod in codici:
            dove = ["codice = %s"]
            parametri: list[Any] = [passo, passo, passo, cod]
            if inizio is not None:
                dove.append("data >= %s")
                parametri.append(inizio)
            if fine is not None:
                dove.append("data < %s")
                parametri.append(fine)
            parametri.append(minuti)
            sql = f"""
                SELECT b,
                       MAX(CASE WHEN rn = 1 THEN apertura END) AS open,
                       MAX(massimo), MIN(minimo),
                       MAX(CASE WHEN rn = cnt THEN chiusura END) AS close,
                       SUM(volume), SUM(volume_quote), SUM(numero_trade),
                       SUM(volume_taker_base), SUM(volume_taker_quote), COUNT(*) AS n
                FROM (
                    SELECT data, apertura, massimo, minimo, chiusura, volume, volume_quote,
                           numero_trade, volume_taker_base, volume_taker_quote,
                           FLOOR(UNIX_TIMESTAMP(data) / %s) AS b,
                           ROW_NUMBER() OVER (PARTITION BY FLOOR(UNIX_TIMESTAMP(data) / %s) ORDER BY data) AS rn,
                           COUNT(*) OVER (PARTITION BY FLOOR(UNIX_TIMESTAMP(data) / %s)) AS cnt
                    FROM FINANCE.ASSET_VALORI_MINUTO WHERE {' AND '.join(dove)}
                ) m
                GROUP BY b HAVING COUNT(*) = %s ORDER BY b
            """
            righe: list[dict] = []
            for (b, ap, ma, mi, ch, vo, vq, nt, tb, tq, n) in self._query(sql, parametri):
                righe.append({"ts": int(b) * minuti * 60_000, "open": ap, "high": ma, "low": mi,
                              "close": ch, "volume": vo, "volume_quote": vq, "trades": int(nt or 0),
                              "taker_buy_base": tb, "taker_buy_quote": tq, "n_minuti": int(n)})
            out[cod] = righe
        return out

    def giornaliere(self, simboli: str | Iterable[str] | None = None, start: Any = None,
                    end: Any = None, fonte: str | None = None) -> dict[str, list[dict]]:
        """Candele giornaliere da ASSET_VALORI: ts, open, high, low, close, volume, value, source."""
        codici = self._risolvi(simboli, MINUTI_GIORNO, start, end)
        inizio, fine = _dt(start), _dt(end)
        out: dict[str, list[dict]] = {}
        for cod in codici:
            sql = ("SELECT data, apertura, massimo, minimo, chiusura, volume, valore, fonte"
                   " FROM FINANCE.ASSET_VALORI WHERE codice = %s")
            parametri: list[Any] = [cod]
            if inizio is not None:
                sql += " AND data >= %s"
                parametri.append(inizio)
            if fine is not None:
                sql += " AND data < %s"
                parametri.append(fine)
            if fonte is not None:
                sql += " AND fonte = %s"
                parametri.append(fonte)
            sql += " ORDER BY data"
            out[cod] = [
                {"ts": _ms(data), "open": ap, "high": ma, "low": mi, "close": ch,
                 "volume": vo, "value": va, "source": fo}
                for (data, ap, ma, mi, ch, vo, va, fo) in self._query(sql, parametri)
            ]
        return out

    def chiusure(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
                 start: Any = None, end: Any = None) -> dict[str, list[float]]:
        """Serie dei soli close (float) per il timeframe richiesto."""
        righe = self.barre(simboli, minuti, start, end)
        return {cod: [float(r["close"]) for r in lista if r["close"] is not None]
                for cod, lista in righe.items()}

    # ------------------------------------------------------------- indicatori

    def _inizio_blocco(self, codice: str, quando: datetime) -> datetime:
        """Primo giorno del blocco contiguo di minuti che contiene `quando`."""
        giorno = quando.replace(hour=0, minute=0, second=0, microsecond=0)
        chiave = (codice, giorno.date())
        if chiave in self._inizi_blocchi:
            return self._inizi_blocchi[chiave]
        righe = self._query(
            "SELECT DATE(data) AS d, COUNT(*) AS n FROM FINANCE.ASSET_VALORI_MINUTO"
            " WHERE codice = %s AND data < %s GROUP BY DATE(data) ORDER BY d DESC LIMIT 60",
            (codice, giorno),
        )
        inizio = giorno
        atteso = giorno.date() - timedelta(days=1)
        for d, n in righe:
            if d == atteso and int(n) == MINUTI_GIORNO:
                inizio = datetime(d.year, d.month, d.day)
                atteso = atteso - timedelta(days=1)
            else:
                break
        self._inizi_blocchi[chiave] = inizio
        return inizio

    def _barre_caldo(self, codice: str, minuti: int, start: Any, end: Any) -> list[dict]:
        """Barre dal blocco che contiene `start` fino a `end` (avvio degli indicatori)."""
        inizio = _dt(start)
        fine = _dt(end)
        if minuti < MINUTI_GIORNO:
            da = self._inizio_blocco(codice, inizio) if inizio is not None else None
            return self.barre([codice], minuti, da, fine).get(codice, [])
        if minuti == MINUTI_GIORNO:
            da = inizio - timedelta(days=120) if inizio is not None else None
            righe = self.giornaliere([codice], da, fine).get(codice, [])
            return [r for r in righe if r["close"] is not None]
        da = inizio - timedelta(days=400) if inizio is not None else None
        righe = self.giornaliere([codice], da, fine).get(codice, [])
        return _aggrega_giorni([r for r in righe if r["close"] is not None], minuti // MINUTI_GIORNO)

    def _calcola(self, simboli: str | Iterable[str] | None, minuti: int, start: Any, end: Any,
                 funzione: Callable[[list[dict]], dict[str, list[float | None]]],
                 ) -> dict[str, list[dict]]:
        """Applica `funzione` alle barre di ogni asset (dal blocco di start) e tiene [start, end)."""
        minuti = int(minuti)
        if minuti > MINUTI_GIORNO and minuti not in GIORNI_AMMESSI:
            raise ValueError(f"minuti={minuti} non ammesso: oltre 1440 solo 4320 (3 giorni)")
        codici = self._risolvi(simboli, minuti, start, end)
        inizio_ms = _ms(_dt(start)) if start is not None else None
        fine_ms = _ms(_dt(end)) if end is not None else None
        passo = minuti * 60_000
        tolleranza = passo if minuti < MINUTI_GIORNO else TOLERANZA_GIORNI * GIORNO_MS
        out: dict[str, list[dict]] = {}
        for cod in codici:
            barre = self._barre_caldo(cod, minuti, start, end)
            righe: list[dict] = []
            for blocco in _spezza_blocchi(barre, passo, tolleranza):
                colonne = funzione(blocco)
                for i, b in enumerate(blocco):
                    ts = int(b["ts"])
                    if inizio_ms is not None and ts < inizio_ms:
                        continue
                    if fine_ms is not None and ts >= fine_ms:
                        break
                    valori = {nome: serie[i] for nome, serie in colonne.items()}
                    if any(v is None for v in valori.values()):
                        continue
                    righe.append({"ts": ts, **valori})
            out[cod] = righe
        return out

    def rsi(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
            periodo: int = 14, start: Any = None, end: Any = None) -> dict[str, list[dict]]:
        """RSI di Wilder: righe {ts, rsi}."""
        return self._calcola(simboli, minuti, start, end,
                             lambda barre: {"rsi": _serie_rsi([float(b["close"]) for b in barre], periodo)})

    def bollinger(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
                  periodo: int = 20, scarto: float = 2.0, start: Any = None,
                  end: Any = None) -> dict[str, list[dict]]:
        """Bande di Bollinger: righe {ts, upper, middle, lower, bb_pos, bb_width_pct}."""
        return self._calcola(simboli, minuti, start, end,
                             lambda barre: _serie_bollinger([float(b["close"]) for b in barre], periodo, scarto))

    def stoch_rsi(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
                  periodo: int = 14, k_smooth: int = 3, d_smooth: int = 3,
                  start: Any = None, end: Any = None) -> dict[str, list[dict]]:
        """Stochastic RSI: righe {ts, k, d} (0..100)."""
        def funzione(barre: list[dict]) -> dict[str, list[float | None]]:
            rsi = _serie_rsi([float(b["close"]) for b in barre], periodo)
            return _serie_stoch_rsi(rsi, periodo, k_smooth, d_smooth)
        return self._calcola(simboli, minuti, start, end, funzione)

    def adx(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
            periodo: int = 14, start: Any = None, end: Any = None) -> dict[str, list[dict]]:
        """ADX di Wilder: righe {ts, adx, pdi, ndi, dx}."""
        def funzione(barre: list[dict]) -> dict[str, list[float | None]]:
            return _serie_adx([float(b["high"]) for b in barre], [float(b["low"]) for b in barre],
                              [float(b["close"]) for b in barre], periodo)
        return self._calcola(simboli, minuti, start, end, funzione)

    def atr(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
            periodo: int = 14, start: Any = None, end: Any = None) -> dict[str, list[dict]]:
        """ATR di Wilder: righe {ts, atr, atr_pct} (prezzo e % del close)."""
        def funzione(barre: list[dict]) -> dict[str, list[float | None]]:
            chiusure = [float(b["close"]) for b in barre]
            atr = _serie_atr([float(b["high"]) for b in barre], [float(b["low"]) for b in barre],
                             chiusure, periodo)
            pct = [None if (v is None or chiusure[i] == 0) else v / chiusure[i] * 100.0
                   for i, v in enumerate(atr)]
            return {"atr": atr, "atr_pct": pct}
        return self._calcola(simboli, minuti, start, end, funzione)

    def ema(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
            periodo_rapido: int = 5, periodo_lento: int = 13, start: Any = None,
            end: Any = None) -> dict[str, list[dict]]:
        """EMA rapida e lenta: righe {ts, ema_fast, ema_slow, ema_diff_pct, trend, slope_fast_pct, slope_slow_pct}."""
        def funzione(barre: list[dict]) -> dict[str, list[float | None]]:
            chiusure = [float(b["close"]) for b in barre]
            rapida = _serie_ema(chiusure, periodo_rapido)
            lenta = _serie_ema(chiusure, periodo_lento)
            n = len(chiusure)
            diff: list[float | None] = [None] * n
            trend: list[float | None] = [None] * n
            sf: list[float | None] = [None] * n
            sl: list[float | None] = [None] * n
            for i in range(n):
                r, s = rapida[i], lenta[i]
                if r is None or s is None or chiusure[i] == 0:
                    continue
                diff[i] = (s - r) / chiusure[i] * 100.0
                trend[i] = 1.0 if r > s else 0.0
                if i > 0 and rapida[i - 1] is not None and lenta[i - 1] is not None:
                    sf[i] = (r - rapida[i - 1]) / chiusure[i] * 100.0
                    sl[i] = (s - lenta[i - 1]) / chiusure[i] * 100.0
            return {"ema_fast": rapida, "ema_slow": lenta, "ema_diff_pct": diff,
                    "trend": trend, "slope_fast_pct": sf, "slope_slow_pct": sl}
        return self._calcola(simboli, minuti, start, end, funzione)

    def rendimenti(self, simboli: str | Iterable[str] | None = None, minuti: int = 60,
                   periodi: Sequence[int] = (1, 5), start: Any = None,
                   end: Any = None) -> dict[str, list[dict]]:
        """Rendimenti percentuali su k barre: righe {ts, ret_1, ret_5, ...}."""
        return self._calcola(simboli, minuti, start, end,
                             lambda barre: _serie_rendimenti([float(b["close"]) for b in barre], periodi))

    def caratteristiche(self, simboli: str | Iterable[str] | None = None, start: Any = None,
                        end: Any = None, regime: str | None = None, minuti: int = 60,
                        ) -> dict[str, list[dict]]:
        """Le 28 colonne del filtro RF (ml_filter.features_single) su candele 60m.

        Senza `regime` restituisce le 24 colonne calcolate (le 4 regime_* sono
        etichette decise a mano); con `regime` (uno di regimes.REGIME_KEYS) le
        aggiunge come fa l'addestramento.
        """
        try:
            from .ml_filter import features_single
        except ImportError:  # importato come modulo di primo livello
            from ml_filter import features_single

        colonne_regime = [f"regime_{k}" for k in features_single.REGIME_KEYS]
        chiave = regime or features_single.REGIME_KEYS[0]

        def funzione(barre: list[dict]) -> dict[str, list[float | None]]:
            indici, righe = features_single.single_feature_rows(barre, chiave)
            serie: dict[str, list[float | None]] = {nome: [None] * len(barre)
                                                     for nome in features_single.SINGLE_FEATURE_NAMES}
            for i, riga in zip(indici, righe):
                for nome, valore in riga.items():
                    serie[nome][i] = valore
            return serie

        risultato = self._calcola(simboli, minuti, start, end, funzione)
        if regime is None:
            for righe in risultato.values():
                for riga in righe:
                    for nome in colonne_regime:
                        riga.pop(nome, None)
        return risultato

    # ------------------------------------ tabella proposta (multi-orizzonte, dal DB)

    def _serie_proposta(self, cod: str, minuti: int, start: Any, end: Any,
                        ) -> dict[int, dict[str, float]]:
        """Serie della tabella proposta per un orizzonte: {ts barra: {colonna: valore}}.

        Indicator calcolati dal principio del blocco contiguo che contiene `start`
        (per i minuti) o dai 120 / 400 giorni prima (per 1 g / 3 g); le righe con
        un valore mancante (tratto di avvio) non compaiono.
        """
        barre = self._barre_caldo(cod, minuti, start, end)
        passo = minuti * 60_000
        tolleranza = passo if minuti < MINUTI_GIORNO else TOLERANZA_GIORNI * GIORNO_MS
        out: dict[int, dict[str, float]] = {}
        for blocco in _spezza_blocchi(barre, passo, tolleranza):
            chiusure = [float(b["close"]) for b in blocco]
            massimi = [float(b["high"]) for b in blocco]
            minimi = [float(b["low"]) for b in blocco]
            bb = _serie_bollinger(chiusure)
            rsi = _serie_rsi(chiusure)
            stoch = _serie_stoch_rsi(rsi)
            adx = _serie_adx(massimi, minimi, chiusure)["adx"]
            rapida = _serie_ema(chiusure, EMA_RAPIDA)
            lenta = _serie_ema(chiusure, EMA_LENTA)
            ritorno = _serie_rendimenti(chiusure, (1,))["ret_1"]
            for i, b in enumerate(blocco):
                r, s, c = rapida[i], lenta[i], chiusure[i]
                if r is None or s is None or c == 0:
                    diff, trend = None, None
                else:
                    diff, trend = (s - r) / c * 100.0, (1.0 if r > s else 0.0)
                valori = (bb["bb_pos"][i], bb["bb_width_pct"][i], rsi[i], stoch["k"][i], stoch["d"][i],
                          adx[i], diff, trend, ritorno[i])
                if any(v is None for v in valori):
                    continue
                out[int(b["ts"])] = dict(zip(COLONNE_PROPOSTA, valori))  # type: ignore[arg-type]
        return out

    def caratteristiche_proposta(self, simboli: str | Iterable[str] | None = None, start: Any = None,
                                 end: Any = None, regime: str | None = None,
                                 orizzonti: Sequence[tuple[int, str]] = ORIZZONTI_PROPOSTA,
                                 ) -> dict[str, list[dict]]:
        """La "tabella proposta" della ricerca multi-orizzonte, calcolata dal DB.

        Una riga per **candela oraria chiusa** (60m): per ciascun orizzonte
        (1h, 4h, 1d, 3d) le stesse nove funzioni — ``bb_pos``, ``bb_width_pct``,
        ``rsi_14``, ``stoch_k``, ``stoch_d``, ``adx_14``, ``ema_diff_pct``,
        ``trend``, ``ret_1`` — con il nome ``<funzione>_<orizzonte>`` (36 colonne).
        Le funzioni a orizzonte entrano **con lo shift di un orizzonte intero**
        (stile as-of): valgono solo se la loro barra e' chiusa entro la fine della
        candela oraria, quindi mai dati del futuro.  La riga esiste solo se tutti
        e quattro gli orizzonti hanno un valore.

        Con ``regime`` (una chiave di ``ml_filter.regimes.REGIME_KEYS``) aggiunge
        le quattro colonne uno-a-uno ``regime_<chiave>``; senza, le omette.
        """
        try:
            from .ml_filter import features_single
        except ImportError:  # importato come modulo di primo livello
            from ml_filter import features_single
        chiavi = features_single.REGIME_KEYS
        if regime is not None and regime not in chiavi:
            raise KeyError(f"regime sconosciuto '{regime}'. Validi: {list(chiavi)}")

        codici = self._risolvi(simboli, 60, start, end)
        inizio, fine = _dt(start), _dt(end)
        inizio_ms = _ms(inizio) if inizio is not None else None
        fine_ms = _ms(fine) if fine is not None else None
        tag_base = orizzonti[0][1]
        out: dict[str, list[dict]] = {}
        for cod in codici:
            serie = {tag: self._serie_proposta(cod, minuti, start, end) for minuti, tag in orizzonti}
            base = serie[tag_base]
            indici = {tag: sorted(serie[tag]) for _, tag in orizzonti[1:]}
            righe: list[dict] = []
            for ts in sorted(base):
                if inizio_ms is not None and ts < inizio_ms:
                    continue
                if fine_ms is not None and ts >= fine_ms:
                    break
                riga: dict[str, float] = {f"{c}_{tag_base}": v for c, v in base[ts].items()}
                chiusura = ts + ORA_MS  # quando la candela oraria e' chiusa
                completo = True
                for minuti, tag in orizzonti[1:]:
                    # barra a orizzonte nota alla chiusura: ts_h + passo <= chiusura
                    j = bisect.bisect_right(indici[tag], chiusura - minuti * 60_000) - 1
                    if j < 0:
                        completo = False
                        break
                    for c, v in serie[tag][indici[tag][j]].items():
                        riga[f"{c}_{tag}"] = v
                if not completo:
                    continue
                if regime is not None:
                    for k in chiavi:
                        riga[f"regime_{k}"] = 1.0 if k == regime else 0.0
                righe.append({"ts": ts, **riga})
            out[cod] = righe
        return out


def _segnaposto(valori: Sequence[Any]) -> str:
    """'(%s, %s, ...)' per una clausola IN."""
    return "(" + ", ".join(["%s"] * len(valori)) + ")"


def _dsn_da_dotenv() -> str | None:
    """FINANCE_DB_DSN dal .env del progetto (se l'ambiente non lo espone)."""
    from pathlib import Path

    radice = Path(__file__).resolve().parents[1]
    for nome in (".env", ".env.local"):
        percorso = radice / nome
        if not percorso.is_file():
            continue
        for riga in percorso.read_text(encoding="utf-8", errors="ignore").splitlines():
            testo = riga.strip()
            if testo.startswith("FINANCE_DB_DSN="):
                return testo.split("=", 1)[1].strip().strip('"').strip("'") or None
    return None


# ------------------------------------------------------------------ riga di comando


def _principale(argv: Sequence[str] | None = None) -> int:  # pragma: no cover
    import argparse
    import json

    ap = argparse.ArgumentParser(description="Prova rapida del repository dal DB FINANCE")
    ap.add_argument("metodo", help="barre_1m, barre, giornaliere, rsi, bollinger, stoch_rsi, adx, atr, ema, rendimenti, caratteristiche")
    ap.add_argument("simbolo", nargs="?", default=None)
    ap.add_argument("minuti", nargs="?", type=int, default=60)
    ap.add_argument("start", nargs="?", default=None)
    ap.add_argument("end", nargs="?", default=None)
    ap.add_argument("--righe", type=int, default=5)
    argomenti = ap.parse_args(argv)

    with MarketDataRepository() as repo:
        metodo = getattr(repo, argomenti.metodo)
        if argomenti.metodo in ("barre_1m", "barre", "giornaliere", "chiusure"):
            dati = metodo(argomenti.simbolo, argomenti.minuti, argomenti.start, argomenti.end)
        elif argomenti.metodo == "caratteristiche":
            dati = metodo(argomenti.simbolo, argomenti.start, argomenti.end)
        else:
            dati = metodo(argomenti.simbolo, argomenti.minuti, argomenti.start, argomenti.end)

    for cod, righe in dati.items():
        print(f"{cod}: {len(righe)} righe")
        for riga in righe[: argomenti.righe]:
            print("  ", json.dumps(riga, default=str))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(_principale())
