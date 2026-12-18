"""Prove dello scrittore delle candele 1m su MySQL (senza DB: esecutore finto)."""
import asyncio
from decimal import Decimal

import pytest

from signal_engine.breakout_1m import Breakout1mEngine
from signal_engine.candle_writer import CandleWriter, codice_da_symbol
from signal_engine.candles import CandleState

# 2026-12-01 10:00:00 UTC in millisecondi
TS_10_00 = 1796119200000
FONTE = "cryptocom_live"


class DummyRedis:
    def __init__(self):
        self.data = {}
        self.lists = {}

    async def get(self, key):
        return self.data.get(key)

    async def set(self, key, value):
        self.data[key] = value

    async def delete(self, key):
        self.data.pop(key, None)

    async def keys(self, pattern):
        return []

    async def lrange(self, key, start, stop):
        return self.lists.get(key, [])[start : stop + 1]

    async def lpush(self, key, value):
        self.lists.setdefault(key, []).insert(0, value)

    async def ltrim(self, key, start, stop):
        self.lists[key] = self.lists.get(key, [])[start : stop + 1]

    async def publish(self, channel, payload):
        return 1


def candela(symbol="BTCUSDT", ts=TS_10_00, prezzo="100", volume="1.5"):
    p = Decimal(prezzo)
    return CandleState(
        symbol=symbol,
        start_ts_ms=ts,
        open=p,
        high=p + 1,
        low=p - 1,
        close=p + Decimal("0.5"),
        volume=Decimal(volume),
        last_tick_ts_ms=ts + 59_999,
    )


class EsecutoreFinto:
    """Registra i lotti; fallisce finche' ``fallisci`` > 0."""

    def __init__(self, fallisci=0):
        self.lotti = []
        self.fallisci = fallisci

    def __call__(self, batch):
        if self.fallisci > 0:
            self.fallisci -= 1
            raise RuntimeError("MySQL giu'")
        self.lotti.append(list(batch))


def test_codice_da_symbol():
    assert codice_da_symbol("BTCUSDT") == "BTC"
    assert codice_da_symbol("btcusdt") == "BTC"
    assert codice_da_symbol("ETHUSDC") == "ETHUSDC"
    assert codice_da_symbol("SOL") == "SOL"


def test_riga_dal_candela_in_utc():
    writer = CandleWriter(enabled=True, dsn="mysql://u:p@127.0.0.1:3306/FINANCE",
                          executor=lambda b: None, fonte=FONTE, codici_validi={"BTC"})
    riga = writer.riga_da_candela(candela())
    assert riga[0] == "BTC"
    assert riga[1] == __import__("datetime").datetime(2026, 12, 1, 10, 0)
    assert riga[2] == Decimal("100")
    assert riga[3] == Decimal("101")
    assert riga[4] == Decimal("99")
    assert riga[5] == Decimal("100.5")
    assert riga[6] == Decimal("1.5")
    assert riga[7] == FONTE


def test_symbol_senza_codice_non_si_accoda():
    writer = CandleWriter(enabled=True, dsn="mysql://u:p@127.0.0.1:3306/FINANCE",
                          executor=lambda b: None, codici_validi={"BTC"})
    assert writer.enqueue(candela(symbol="ZZZUSDT")) is False
    assert writer.stato()["buffered"] == 0
    assert writer.enqueue(candela(symbol="BTCUSDT")) is True
    assert writer.stato()["buffered"] == 1


def test_disattivato_non_accoda():
    writer = CandleWriter(enabled=False, dsn="mysql://u:p@127.0.0.1:3306/FINANCE",
                          executor=lambda b: None)
    assert writer.enqueue(candela()) is False
    assert writer.stato()["buffered"] == 0


@pytest.mark.asyncio
async def test_flush_scrive_un_lotto():
    finto = EsecutoreFinto()
    writer = CandleWriter(enabled=True, dsn=None, executor=finto, flush_interval=60,
                          codici_validi={"BTC", "ETH"})
    await writer.start()
    writer.enqueue(candela("BTCUSDT"))
    writer.enqueue(candela("ETHUSDT", prezzo="2000"))
    assert writer.stato()["buffered"] == 2
    assert await writer.flush() == 2
    assert writer.stato()["buffered"] == 0
    assert writer.stato()["scritte"] == 2
    assert len(finto.lotti) == 1 and len(finto.lotti[0]) == 2
    assert [r[0] for r in finto.lotti[0]] == ["BTC", "ETH"]
    await writer.stop()


@pytest.mark.asyncio
async def test_flush_automatico_in_Background():
    finto = EsecutoreFinto()
    writer = CandleWriter(enabled=True, dsn=None, executor=finto, flush_interval=0.05,
                          codici_validi={"BTC"})
    await writer.start()
    writer.enqueue(candela())
    await asyncio.sleep(0.25)
    assert writer.stato()["scritte"] == 1
    assert writer.stato()["buffered"] == 0
    await writer.stop()


@pytest.mark.asyncio
async def test_errore_lascia_le_righe_in_coda_e_ritenta():
    finto = EsecutoreFinto(fallisci=1)
    writer = CandleWriter(enabled=True, dsn=None, executor=finto, flush_interval=60,
                          codici_validi={"BTC"})
    await writer.start()
    writer.enqueue(candela())
    assert await writer.flush() == 0
    assert writer.stato()["buffered"] == 1
    assert writer.stato()["errori"] == 1
    assert await writer.flush() == 1
    assert writer.stato()["buffered"] == 0
    assert writer.stato()["scritte"] == 1
    await writer.stop()


@pytest.mark.asyncio
async def test_batch_piu_grande_del_tetto_si_svuota_a_piu_giri():
    finto = EsecutoreFinto()
    writer = CandleWriter(enabled=True, dsn=None, executor=finto, flush_interval=60,
                          max_batch=2, codici_validi={"BTC"})
    await writer.start()
    for _ in range(5):
        writer.enqueue(candela())
    assert await writer.flush() == 2
    assert await writer.flush() == 2
    assert await writer.flush() == 1
    assert writer.stato()["buffered"] == 0
    assert sum(len(l) for l in finto.lotti) == 5
    await writer.stop()


@pytest.mark.asyncio
async def test_breakout_engine_consegna_la_candela_chiusa_al_writer():
    """Percorso vero: due tick in minuti diversi -> la candela chiusa finisce nel writer."""
    finto = EsecutoreFinto()
    writer = CandleWriter(enabled=True, dsn=None, executor=finto, flush_interval=60,
                          codici_validi={"BTC"})
    await writer.start()
    engine = Breakout1mEngine(DummyRedis(), {"breakout_enabled": True}, candle_writer=writer)

    await engine.process_tick({"symbol": "BTCUSDT", "price": Decimal("100"), "qty": Decimal("1"),
                               "timestamp_ms": TS_10_00 + 1_000})
    await engine.process_tick({"symbol": "BTCUSDT", "price": Decimal("101"), "qty": Decimal("2"),
                               "timestamp_ms": TS_10_00 + 2_000})
    assert writer.stato()["buffered"] == 0  # minuto ancora aperto: nulla da scrivere

    await engine.process_tick({"symbol": "BTCUSDT", "price": Decimal("102"), "qty": Decimal("0.5"),
                               "timestamp_ms": TS_10_00 + 61_000})
    assert writer.stato()["buffered"] == 1  # candela del minuto 10:00 chiusa

    assert await writer.flush() == 1
    riga = finto.lotti[0][0]
    assert riga[0] == "BTC"
    assert riga[2] == Decimal("100")   # open
    assert riga[3] == Decimal("101")   # high
    assert riga[4] == Decimal("100")   # low
    assert riga[5] == Decimal("101")   # close
    assert riga[6] == Decimal("3")     # volume 1 + 2
    await writer.stop()
