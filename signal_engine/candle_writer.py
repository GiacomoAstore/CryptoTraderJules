"""Scrittura parallela su MySQL ``FINANCE.ASSET_VALORI_MINUTO`` delle candele 1m chiuse.

Ogni candela chiusa da ``Breakout1mEngine`` va su Redis
(``signal_engine:1m_candle_history:{SYMBOL}``) e, **senza bloccare il motore**,
viene accodata qui: un task di sfondo svuota la coda ogni
``MINUTE_DB_FLUSH_INTERVAL_SEC`` secondi con un solo INSERT multiplo
(``ON DUPLICATE KEY UPDATE``: riavvii e riscritture aggiornano la riga, non
creano doppioni).  Se il DB non risponde le righe restano in coda e si ritenta
al giro dopo; nessuna eccezione arriva al motore dei segnali.

Variabili d'ambiente:

    MINUTE_DB_ENABLED               "true" (default) | "false"
    FINANCE_DB_DSN                  mysql://utente:***@host:porta/FINANCE
    MINUTE_DB_FONTE                 default "cryptocom_live"
    MINUTE_DB_FLUSH_INTERVAL_SEC    default 1.0
    MINUTE_DB_FLUSH_MAX_BATCH       default 200

Uso::

    writer = CandleWriter()
    await writer.start()          # non solleva se il DB non risponde
    writer.enqueue(candle)        # sincrono, mai bloccante
    await writer.stop()
"""
from __future__ import annotations

import asyncio
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Iterable

logger = logging.getLogger("CandleWriter")

INSERT_SQL = """
INSERT INTO FINANCE.ASSET_VALORI_MINUTO
    (codice, data, apertura, massimo, minimo, chiusura, volume, fonte)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
ON DUPLICATE KEY UPDATE
    apertura = VALUES(apertura),
    massimo  = VALUES(massimo),
    minimo   = VALUES(minimo),
    chiusura = VALUES(chiusura),
    volume   = VALUES(volume),
    fonte    = VALUES(fonte)
"""

#: oltre questo numero di righe in coda (DB giu' a lungo) le nuove si scartano
MAX_BUFFER_RIGHE = 100_000


def _vero(valore: str | None, default: bool = True) -> bool:
    if valore is None:
        return default
    return valore.strip().lower() in ("1", "true", "yes", "si", "sì", "on")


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


def _dt_utc(ts_ms: int) -> datetime:
    """datetime UTC-naive (come la colonna ``data``) dall'inizio del minuto in ms."""
    return datetime.fromtimestamp(ts_ms / 1000.0, tz=timezone.utc).replace(tzinfo=None)


def codice_da_symbol(symbol: str) -> str:
    """'BTCUSDT' -> 'BTC' (toglie il suffisso USDT se c'e')."""
    s = str(symbol).upper().strip()
    return s[:-4] if s.endswith("USDT") and len(s) > 4 else s


class CandleWriter:
    """Coda di candele 1m chiusa + scrittore a lotti su MySQL."""

    def __init__(
        self,
        *,
        enabled: bool | None = None,
        dsn: str | None = None,
        fonte: str | None = None,
        flush_interval: float | None = None,
        max_batch: int | None = None,
        executor: Callable[[list[tuple]], None] | None = None,
        codici_validi: Iterable[str] | None = None,
    ) -> None:
        self.enabled = (
            _vero(os.getenv("MINUTE_DB_ENABLED")) if enabled is None else bool(enabled)
        )
        self.dsn = dsn or os.environ.get("FINANCE_DB_DSN") or _dsn_da_dotenv()
        self.fonte = fonte or os.getenv("MINUTE_DB_FONTE", "cryptocom_live")
        self.flush_interval = float(
            flush_interval if flush_interval is not None
            else os.getenv("MINUTE_DB_FLUSH_INTERVAL_SEC", "1.0")
        )
        self.max_batch = int(
            max_batch if max_batch is not None
            else os.getenv("MINUTE_DB_FLUSH_MAX_BATCH", "200")
        )
        self._executor_fn = executor
        self._codici_validi: set[str] | None = (
            {str(c).upper() for c in codici_validi} if codici_validi is not None else None
        )
        self._buffer: list[tuple] = []
        self._lock: asyncio.Lock | None = None
        self._task: asyncio.Task | None = None
        self._thread: ThreadPoolExecutor | None = None
        self._conn: Any = None
        self._scritte = 0
        self._errori = 0
        self._ultimo_flush_ms = 0
        self._codici_ignoti_loggati: set[str] = set()

    # ------------------------------------------------------------------ ciclo

    async def start(self) -> None:
        """Avvia il task di sfondo. Non si blocca sul DB e non solleva."""
        if not self.enabled:
            logger.info("CandleWriter disattivato (MINUTE_DB_ENABLED=false)")
            return
        if not self.dsn and self._executor_fn is None:
            logger.error("CandleWriter senza FINANCE_DB_DSN: nessuna scrittura su MySQL")
            self.enabled = False
            return
        if self._lock is None:
            self._lock = asyncio.Lock()
        if self._executor_fn is None:
            self._thread = ThreadPoolExecutor(max_workers=1, thread_name_prefix="candle_mysql")
            # codici ammessi (FINANCE.ASSET) per filtrare gia' in enqueue; se il DB
            # non risponde si riprova alla prima scrittura
            try:
                await asyncio.get_running_loop().run_in_executor(self._thread, self._carica_codici)
            except Exception as exc:
                logger.warning(
                    "CandleWriter: codici ASSET non caricati all'avvio (%s); riprovo alla prima scrittura",
                    exc,
                )
        if self._task is None:
            self._task = asyncio.create_task(self._flush_loop())
        logger.info(
            "CandleWriter avviato (ogni %.1fs, max_batch=%d, fonte=%s)",
            self.flush_interval,
            self.max_batch,
            self.fonte,
        )

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        try:
            await self.flush()
        except Exception as exc:  # pragma: no cover - difensivo
            logger.error("CandleWriter stop: flush finale fallito: %s", exc)
        if self._thread is not None:
            self._thread.shutdown(wait=False)
            self._thread = None
        self._chiudi_conn()

    # --------------------------------------------------------------- scrittura

    def enqueue(self, candle: Any) -> bool:
        """Accoda una candela chiusa. Sincrono e non bloccante: mai eccezioni."""
        try:
            if not self.enabled:
                return False
            riga = self.riga_da_candela(candle)
            if riga is None:
                return False
            if len(self._buffer) >= MAX_BUFFER_RIGHE:
                if len(self._buffer) == MAX_BUFFER_RIGHE:
                    logger.error(
                        "CandleWriter: coda piena (%d righe), candele scartate fino al prossimo flush",
                        MAX_BUFFER_RIGHE,
                    )
                return False
            self._buffer.append(riga)
            return True
        except Exception as exc:  # una candela malformata non deve fermare il motore
            logger.error("CandleWriter: candela non accodabile: %s", exc)
            return False

    def riga_da_candela(self, candle: Any) -> tuple | None:
        """Riga per MySQL da CandleState (o oggetto con gli stessi attributi)."""
        codice = self._codice(str(candle.symbol))
        if codice is None:
            return None
        return (
            codice,
            _dt_utc(int(candle.start_ts_ms)),
            candle.open,
            candle.high,
            candle.low,
            candle.close,
            candle.volume,
            self.fonte,
        )

    def _codice(self, symbol: str) -> str | None:
        codice = codice_da_symbol(symbol)
        if not codice:
            return None
        if self._codici_validi is not None and codice not in self._codici_validi:
            if symbol not in self._codici_ignoti_loggati:
                self._codici_ignoti_loggati.add(symbol)
                logger.warning("CandleWriter: symbol %s senza codice in ASSET, salto", symbol)
            return None
        return codice

    async def flush(self) -> int:
        """Svuota la coda. Ritorna il numero di righe scritte."""
        if self._lock is None:
            self._lock = asyncio.Lock()
        async with self._lock:
            return await self._flush_locked()

    async def _flush_locked(self) -> int:
        if not self._buffer:
            return 0
        batch = self._buffer[: self.max_batch]
        self._buffer = self._buffer[self.max_batch :]
        try:
            scritte = await self._esegui(batch)
        except Exception as exc:
            self._errori += 1
            logger.error(
                "CandleWriter: scrittura su MySQL fallita (%d righe, restano in coda): %s",
                len(batch),
                exc,
            )
            self._buffer = batch + self._buffer
            self._chiudi_conn()
            return 0
        self._scritte += scritte
        self._ultimo_flush_ms = int(time.time() * 1000)
        return scritte

    async def _esegui(self, batch: list[tuple]) -> int:
        """Esegue il lotto nel thread dedicato; ritorna le righe scritte davvero."""
        loop = asyncio.get_running_loop()
        if self._executor_fn is not None:
            esito = await loop.run_in_executor(self._thread, self._executor_fn, batch)
        else:
            esito = await loop.run_in_executor(self._thread, self._scrivi_su_mysql, batch)
        return int(esito) if isinstance(esito, int) else len(batch)

    async def _flush_loop(self) -> None:
        while True:
            await asyncio.sleep(self.flush_interval)
            try:
                while self._buffer:
                    if await self.flush() == 0:
                        break
            except Exception as exc:  # pragma: no cover - il task non deve morire
                logger.error("CandleWriter: giro di flush fallito: %s", exc)

    # ------------------------------------------------------------- esecuzione

    def _parametri_conn(self) -> dict[str, Any]:
        from urllib.parse import unquote, urlsplit

        parti = urlsplit(self.dsn or "")
        if parti.scheme not in ("mysql", "mariadb"):
            raise ValueError(f"FINANCE_DB_DSN non valido (serve mysql://...): {parti.scheme!r}")
        return {
            "host": parti.hostname or "127.0.0.1",
            "port": parti.port or 3306,
            "user": unquote(parti.username or ""),
            "password": unquote(parti.password or ""),
            "database": parti.path.lstrip("/"),
            "charset": "utf8mb4",
            "autocommit": True,
        }

    def _chiudi_conn(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def _conn_mysql(self) -> Any:
        if self._conn is not None:
            try:
                self._conn.ping(reconnect=True)
                return self._conn
            except Exception:
                self._chiudi_conn()
        import pymysql

        conn = pymysql.connect(**self._parametri_conn())
        with conn.cursor() as cur:
            cur.execute("SET time_zone = '+00:00'")
        self._conn = conn
        return conn

    def _carica_codici(self) -> set[str]:
        if self._codici_validi is not None:
            return self._codici_validi
        conn = self._conn_mysql()
        with conn.cursor() as cur:
            cur.execute("SELECT codice FROM FINANCE.ASSET")
            self._codici_validi = {str(r[0]).upper() for r in cur.fetchall()}
        return self._codici_validi

    def _scrivi_su_mysql(self, batch: list[tuple]) -> int:
        """Eseguita in un thread dedicato: connessione unica, riuso fra i giri."""
        conn = self._conn_mysql()
        if self._codici_validi is None:
            self._carica_codici()
        ammessi = [r for r in batch if r[0] in (self._codici_validi or {r[0] for r in batch})]
        if len(ammessi) != len(batch):
            logger.warning(
                "CandleWriter: %d righe con codice assente da ASSET, scartate",
                len(batch) - len(ammessi),
            )
        if not ammessi:
            return 0
        with conn.cursor() as cur:
            cur.executemany(INSERT_SQL, ammessi)
        conn.commit()
        return len(ammessi)

    # ------------------------------------------------------------------ stato

    def stato(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "buffered": len(self._buffer),
            "scritte": self._scritte,
            "errori": self._errori,
            "ultimo_flush_ms": self._ultimo_flush_ms,
            "fonte": self.fonte,
        }
