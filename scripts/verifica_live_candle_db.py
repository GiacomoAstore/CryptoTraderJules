"""Confronto dal vivo: candele 1m chiuse su Redis contro righe in FINANCE.ASSET_VALORI_MINUTO.

Legge ``signal_engine:1m_candle_history:{SYMBOL}`` da Redis (via docker exec sul
container cryptoscalper_redis) e per ogni candela degli ultimi minuti cerca la
riga corrispondente in MySQL (fonte='cryptocom_live'), confrontando i valori.

    python scripts/verifica_live_candle_db.py --symbols BTCUSDT,ETHUSDT --minuti 10
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

import pymysql  # noqa: E402

from candle_writer import CandleWriter, codice_da_symbol  # noqa: E402

REDIS_CONTAINER = "cryptoscalper_redis"
FONTE = "cryptocom_live"


def redis_lrange(chiave: str, stop: int = 50) -> list[dict]:
    uscita = subprocess.run(
        ["docker", "exec", REDIS_CONTAINER, "redis-cli", "--raw", "LRANGE", chiave, "0", str(stop)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if uscita.returncode != 0:
        raise RuntimeError(f"redis-cli {chiave}: {uscita.stderr.strip()[:200]}")
    candele = []
    for riga in uscita.stdout.splitlines():
        riga = riga.strip()
        if not riga.startswith("{"):
            continue
        try:
            candele.append(json.loads(riga))
        except json.JSONDecodeError:
            continue
    return candele


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT,XRPUSDT,ADAUSDT,DOGEUSDT,AVAXUSDT,DOTUSDT,LINKUSDT,NEARUSDT")
    ap.add_argument("--minuti", type=float, default=10.0)
    args = ap.parse_args()

    adesso_ms = int(datetime.now(tz=timezone.utc).timestamp() * 1000)
    soglia_ms = adesso_ms - int(args.minuti * 60_000)

    w = CandleWriter(enabled=True, fonte=FONTE)
    conn = pymysql.connect(**w._parametri_conn())
    esiti: list[tuple[str, bool, str]] = []
    try:
        for symbol in [s.strip().upper() for s in args.symbols.split(",") if s.strip()]:
            try:
                candele = redis_lrange(f"signal_engine:1m_candle_history:{symbol}")
            except Exception as exc:
                esiti.append((symbol, False, f"redis: {exc}"))
                continue
            recenti = [c for c in candele if int(c.get("start_ts_ms", 0)) >= soglia_ms]
            if not recenti:
                esiti.append((symbol, False, "nessuna candela chiusa recente su Redis"))
                continue
            codice = codice_da_symbol(symbol)
            mancanti, diversi, uguali = 0, [], 0
            with conn.cursor() as cur:
                for c in recenti:
                    ts = int(c["start_ts_ms"])
                    data = datetime.fromtimestamp(ts / 1000.0, tz=timezone.utc).replace(tzinfo=None)
                    cur.execute(
                        "SELECT apertura, massimo, minimo, chiusura, volume, fonte "
                        "FROM FINANCE.ASSET_VALORI_MINUTO WHERE codice=%s AND data=%s",
                        (codice, data),
                    )
                    riga = cur.fetchone()
                    if riga is None:
                        mancanti += 1
                        continue
                    attesa = (
                        Decimal(str(c["open"])), Decimal(str(c["high"])), Decimal(str(c["low"])),
                        Decimal(str(c["close"])), Decimal(str(c["volume"])),
                    )
                    trovate = (Decimal(riga[0]), Decimal(riga[1]), Decimal(riga[2]),
                               Decimal(riga[3]), Decimal(riga[4]))
                    if trovate == attesa:
                        uguali += 1
                    else:
                        diversi.append((data.isoformat(), [str(x) for x in attesa], [str(x) for x in trovate]))
            ok = mancanti == 0 and not diversi and uguali == len(recenti)
            dettaglio = f"ultimi {args.minuti:g} min: {len(recenti)} candele, {uguali} giuste, {mancanti} mancanti, {len(diversi)} diverse"
            if diversi:
                dettaglio += f" es. {diversi[0]}"
            esiti.append((f"{symbol}", ok, dettaglio))
    finally:
        conn.close()

    for nome, ok, dettaglio in esiti:
        print(f"{'PASS' if ok else 'FAIL'}  {nome:<10} {dettaglio}")
    falliti = sum(1 for _, ok, _ in esiti if not ok)
    print(f"\n{'PASS' if falliti == 0 else 'FAIL'}: {len(esiti) - falliti}/{len(esiti)} simboli con tutti i minuti recenti in MySQL")
    return 0 if falliti == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
