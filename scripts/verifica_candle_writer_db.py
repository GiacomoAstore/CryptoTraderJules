"""Verifica su MySQL reale di ``CandleWriter``: candele accodate -> righe in ASSET_VALORI_MINUTO.

Scrive su un minuto di prova passato (2026-12-01 10:00 UTC) con ``fonte='verifica_candele_1m'``,
controlla i valori, riscrive per provare l'aggiornamento (ON DUPLICATE KEY UPDATE),
poi cancella le righe di prova.

    python scripts/verifica_candle_writer_db.py
"""
from __future__ import annotations

import asyncio
import sys
from datetime import datetime
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

import pymysql  # noqa: E402

from candle_writer import CandleWriter  # noqa: E402
from candles import CandleState  # noqa: E402

MINUTO = 1796119200000  # 2026-12-01 10:00:00 UTC
DATA = datetime(2026, 12, 1, 10, 0, 0)
FONTE = "verifica_candele_1m"


def conn():
    w = CandleWriter(enabled=True, fonte=FONTE)
    return pymysql.connect(**w._parametri_conn())


def righe_prova(c):
    with c.cursor() as cur:
        cur.execute(
            "SELECT codice, data, apertura, massimo, minimo, chiusura, volume, fonte "
            "FROM FINANCE.ASSET_VALORI_MINUTO WHERE fonte=%s ORDER BY codice",
            (FONTE,),
        )
        return {r[0]: r for r in cur.fetchall()}


def pulisci(c):
    with c.cursor() as cur:
        cur.execute("DELETE FROM FINANCE.ASSET_VALORI_MINUTO WHERE fonte=%s", (FONTE,))
    c.commit()


def candela(symbol, o, h, l, cl, v):
    return CandleState(symbol=symbol, start_ts_ms=MINUTO, open=Decimal(o), high=Decimal(h),
                       low=Decimal(l), close=Decimal(cl), volume=Decimal(v),
                       last_tick_ts_ms=MINUTO + 59_000)


async def ciclo(candele):
    w = CandleWriter(enabled=True, fonte=FONTE, flush_interval=60)
    await w.start()
    accodate = sum(1 for c in candele if w.enqueue(c))
    await w.stop()  # stop fa il flush finale
    return accodate, w.stato()


def main() -> int:
    esiti = []
    c = conn()
    try:
        pulisci(c)
        # 1) prima scrittura
        acc, stato = asyncio.run(ciclo([
            candela("BTCUSDT", "90000", "90500.5", "89900.5", "90321.25", "12.3456789"),
            candela("ETHUSDT", "3000", "3010", "2990", "3005", "100.5"),
            candela("ZZZUSDT", "1", "2", "0.5", "1.5", "10"),  # codice assente in ASSET: scartata
        ]))
        r = righe_prova(c)
        esiti.append(("accodate 2 su 3 (ZZZUSDT scartata)", acc == 2))
        esiti.append(("2 righe in tabella", sorted(r) == ["BTC", "ETH"]))
        btc = r.get("BTC")
        ok_btc = btc is not None and (
            btc[1], btc[2], btc[3], btc[4], btc[5], btc[6], btc[7]
        ) == (DATA, Decimal("90000.000000"), Decimal("90500.500000"), Decimal("89900.500000"),
              Decimal("90321.250000"), Decimal("12.34567890"), FONTE)
        esiti.append(("valori BTC uguali (OHLCV, data UTC, fonte)", ok_btc))
        if not ok_btc:
            print("  riga BTC trovata:", btc)

        # 2) riscrittura stessa chiave: aggiorna, non duplica
        acc2, stato2 = asyncio.run(ciclo([
            candela("BTCUSDT", "90000", "90600", "89900.5", "90555.5", "13"),
        ]))
        r2 = righe_prova(c)
        btc2 = r2.get("BTC")
        esiti.append(("riscrittura: 1 riga, chiusura aggiornata",
                      btc2 is not None and btc2[5] == Decimal("90555.500000")
                      and btc2[3] == Decimal("90600.000000") and len(r2) == 2))

        # 3) pulizia
        pulisci(c)
        esiti.append(("pulizia: 0 righe di prova rimaste", len(righe_prova(c)) == 0))
    finally:
        c.close()

    for nome, ok in esiti:
        print(("PASS  " if ok else "FAIL  ") + nome)
    falliti = sum(1 for _, ok in esiti if not ok)
    print(f"\n{'PASS' if falliti == 0 else 'FAIL'}: {len(esiti) - falliti}/{len(esiti)}")
    return 0 if falliti == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
