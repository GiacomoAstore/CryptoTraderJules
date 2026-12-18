"""Scarica le candele giornaliere (1d) da Binance e le scrive in FINANCE.ASSET_VALORI.

Serve a dare 1d e 3d (colonne della tabella proposta) a TUTTE le coppie che hanno i minuti:
le 7 coppie senza storico investing (APT ATOM BCH LTC TRX UNI XLM) prima avevano solo i
giorni ricavati dai minuti (8 mesi), senza i 120/400 giorni di avviamento.

    python scripts/caricare_giornaliere_binance.py            # tutte le coppie con minuti
    python scripts/caricare_giornaliere_binance.py --symbols ADA,APT --start 2020-01-01

Uso: fonte 'binance'; PK (data, codice) -> le righe gia' presenti negli 8 mesi vengono
riscritte con i valori della candela giornaliera ufficiale.  `valore` e `valore_pubb`
sono la variazione % della chiusura sul giorno prima (convenzione del DB).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from market_data import MarketDataRepository  # noqa: E402

API = "https://api.binance.com/api/v3/klines"
GIORNO_MS = 86_400_000


def scarica(sym: str, inizio_ms: int, fine_ms: int) -> list[list]:
    righe: list[list] = []
    t = inizio_ms
    while t < fine_ms:
        url = f"{API}?symbol={sym}&interval=1d&startTime={t}&endTime={fine_ms}&limit=1000"
        with urllib.request.urlopen(url, timeout=30) as r:
            blocco = json.loads(r.read().decode())
        if not blocco:
            break
        righe.extend(blocco)
        ultimo = int(blocco[-1][0])
        if ultimo + GIORNO_MS <= t:
            break
        t = ultimo + GIORNO_MS
        time.sleep(0.15)
    return righe


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="", help="codici DB (es. APT,BTC); vuoto = tutte quelle con minuti")
    ap.add_argument("--start", default="2017-01-01")
    ap.add_argument("--fonte", default="binance")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    repo = MarketDataRepository()
    try:
        codici = ([c.strip() for c in args.symbols.split(",") if c.strip()]
                  if args.symbols else repo.simboli(minuti=1))
        inizio = int(datetime.strptime(args.start, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp() * 1000)
        fine = int(datetime.now(timezone.utc).timestamp() * 1000)

        connessione = repo._connetti()  # noqa: SLF001 - stessa classe, script operativo (autocommit)
        cur = connessione.cursor()
        sql = (
            "INSERT INTO FINANCE.ASSET_VALORI"
            " (data, codice, data_pubb, valore, valore_pubb, apertura, chiusura, minimo, massimo, volume, fonte)"
            " VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
            " ON DUPLICATE KEY UPDATE data_pubb=VALUES(data_pubb), valore=VALUES(valore),"
            " valore_pubb=VALUES(valore_pubb), apertura=VALUES(apertura), chiusura=VALUES(chiusura),"
            " minimo=VALUES(minimo), massimo=VALUES(massimo), volume=VALUES(volume), fonte=VALUES(fonte)"
        )
        for codice in codici:
            sym = f"{codice}USDT"
            try:
                klines = scarica(sym, inizio, fine)
            except Exception as e:  # noqa: BLE001
                print(f"{codice}: errore download {e!r}")
                continue
            if not klines:
                print(f"{codice}: nessuna candela giornaliera per {sym}")
                continue
            righe = []
            chiusura_prec: Decimal | None = None
            for k in klines:
                data = datetime.fromtimestamp(int(k[0]) / 1000, tz=timezone.utc).replace(tzinfo=None)
                ap_, ma_, mi_, ch_ = (Decimal(str(k[1])), Decimal(str(k[2])), Decimal(str(k[3])), Decimal(str(k[4])))
                vol = Decimal(str(k[5]))
                variazione = None
                if chiusura_prec is not None and chiusura_prec != 0:
                    variazione = ((ch_ / chiusura_prec) - 1) * 100
                chiusura_prec = ch_
                righe.append((data, codice, data, variazione, variazione, ap_, ch_, mi_, ma_, vol, args.fonte))
            if args.dry_run:
                print(f"{codice}: {len(righe)} righe dal {righe[0][0].date()} al {righe[-1][0].date()} (prova)")
                continue
            cur.executemany(sql, righe)
            connessione.commit()
            print(f"{codice}: {len(righe)} righe dal {righe[0][0].date()} al {righe[-1][0].date()}")
        cur.close()
    finally:
        repo.chiudi()


if __name__ == "__main__":
    main()
