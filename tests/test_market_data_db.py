"""Test di signal_engine/market_data.py.

Le prove sulle funzioni pure girano sempre; quelle che leggono il DB FINANCE
si saltano se `FINANCE_DB_DSN` non e' raggiungibile (il .env del progetto la
contiene: in quel caso girano).
"""
from __future__ import annotations

import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "signal_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "signal_engine"))

import market_data as md  # noqa: E402
from market_data import (  # noqa: E402
    MarketDataRepository,
    _aggrega_giorni,
    _da_ms,
    _dt,
    _ms,
    _serie_adx,
    _serie_atr,
    _serie_bollinger,
    _serie_ema,
    _serie_rendimenti,
    _serie_rsi,
    _serie_stoch_rsi,
    _spezza_blocchi,
)


# ------------------------------------------------------------ funzioni pure


def _crescenti(n: int, passo: float = 1.0) -> list[float]:
    return [100.0 + i * passo for i in range(n)]


def test_rsi_serie_costante_non_supera_nessun_valore_prima_del_periodo():
    serie = _serie_rsi([100.0] * 40, 14)
    assert serie[:14] == [None] * 14
    assert serie[14] == 100.0  # nessuna perdita -> RSI 100


def test_rsi_serie_crescente():
    serie = _serie_rsi(_crescenti(40), 14)
    assert all(v is None for v in serie[:14])
    assert all(v == pytest.approx(100.0) for v in serie[14:])


def test_bollinger_costante():
    out = _serie_bollinger([50.0] * 25, 20, 2.0)
    assert out["bb_pos"][18] is None
    assert out["upper"][19] == pytest.approx(50.0)
    assert out["lower"][19] == pytest.approx(50.0)
    assert out["bb_pos"][19] == pytest.approx(0.5)  # larghezza nulla -> centro
    assert out["bb_width_pct"][19] == pytest.approx(0.0)


def test_bollinger_posizione_e_ampiezza():
    closes = [100.0 + (i % 5) for i in range(40)]
    out = _serie_bollinger(closes, 20, 2.0)
    i = 30
    finestra = closes[i - 19:i + 1]
    media = sum(finestra) / 20
    sd = (sum((c - media) ** 2 for c in finestra) / 20) ** 0.5
    assert out["middle"][i] == pytest.approx(media)
    assert out["upper"][i] == pytest.approx(media + 2 * sd)
    assert out["bb_pos"][i] == pytest.approx((closes[i] - (media - 2 * sd)) / (4 * sd))
    assert out["bb_width_pct"][i] == pytest.approx(4 * sd / media * 100)


def test_stoch_rsi_avvio_e_limiti():
    clos = _crescenti(80) + _crescenti(10)[::-1]
    rsi = _serie_rsi(clos, 14)
    out = _serie_stoch_rsi(rsi, 14, 3, 3)
    primo_rsi = 14
    assert out["k"][primo_rsi + 13] is None  # serve la finestra di 14 RSI
    primo_k = next(i for i, v in enumerate(out["k"]) if v is not None)
    primo_d = next(i for i, v in enumerate(out["d"]) if v is not None)
    assert primo_k > primo_rsi + 13
    assert primo_d == primo_k + 2
    for v in out["k"] + out["d"]:
        if v is not None:
            assert 0.0 <= v <= 100.0


def test_adx_e_atr_avvio():
    highs = [101.0 + i * 0.5 for i in range(60)]
    lows = [99.0 + i * 0.5 for i in range(60)]
    closes = [100.0 + i * 0.5 for i in range(60)]
    adx = _serie_adx(highs, lows, closes, 14)
    primo = next(i for i, v in enumerate(adx["adx"]) if v is not None)
    assert primo == 27  # 14 Wilder su TR/DM + 14 DX
    assert adx["adx"][primo] == pytest.approx(100.0, abs=1e-6)  # trend su, nessun -DI
    atr = _serie_atr(highs, lows, closes, 14)
    assert atr[:14] == [None] * 14
    assert atr[14] is not None


def test_ema_semina_con_media_e_rendimenti():
    valori = _crescenti(20)
    ema = _serie_ema(valori, 5)
    assert ema[:4] == [None] * 4
    assert ema[4] == pytest.approx(sum(valori[:5]) / 5)
    ret = _serie_rendimenti(valori, (1, 3))
    assert ret["ret_1"][0] is None and ret["ret_1"][1] == pytest.approx(1.0 / 100.0 * 100.0)
    assert ret["ret_3"][2] is None and ret["ret_3"][3] == pytest.approx(3.0 / 100.0 * 100.0)


def test_aggrega_giorni_e_spezza_blocchi():
    righe = [{"ts": i * md.GIORNO_MS, "open": float(i), "high": float(i) + 1, "low": float(i) - 1,
              "close": float(i) + 0.5, "volume": 10.0} for i in range(6)]
    out = _aggrega_giorni(righe, 3)
    assert len(out) == 2
    assert out[0]["ts"] == 0 and out[0]["open"] == 0.0 and out[0]["close"] == 2.5
    assert out[0]["high"] == 3.0 and out[0]["low"] == -1.0 and out[0]["volume"] == 30.0
    assert out[0]["n_giorni"] == 3 and out[1]["ts"] == 3 * md.GIORNO_MS

    barre = [{"ts": i * 60_000} for i in range(4)] + [{"ts": 10 * 60_000}, {"ts": 11 * 60_000}]
    assert [len(b) for b in _spezza_blocchi(barre, 60_000)] == [4, 2]


def test_tempo_andata_ritorno():
    quando = _dt("2025-09-01 12:34")
    assert quando.year == 2025 and quando.month == 9 and quando.minute == 34
    assert _da_ms(_ms(quando)) == quando
    assert _ms(_dt("1970-01-01")) == 0
    assert _ms(_dt("2025-09-01")) == 1756684800000
    with pytest.raises(ValueError):
        _dt("domani")


# ------------------------------------------------------------- integrazione DB


def _repo():
    try:
        repo = MarketDataRepository()
        repo.simboli(1)
        return repo
    except Exception as exc:  # pragma: no cover
        pytest.skip(f"DB FINANCE non raggiungibile: {exc}")


@pytest.fixture(scope="module")
def repo():
    r = _repo()
    yield r
    r.chiudi()


def test_simboli_dinamici(repo):
    tutti = repo.simboli(1)
    assert len(tutti) == 17 and "BTC" in tutti
    solo_2022 = repo.simboli(1, "2022-06-01", "2022-07-01")
    assert "APT" not in solo_2022 and len(solo_2022) == 16
    assert repo.simboli(1, "2010-01-01", "2010-02-01") == []


def test_barre_60m_giorno(repo):
    righe = repo.barre("BTC", 60, "2025-09-01", "2025-09-02")["BTC"]
    assert len(righe) == 24
    assert righe[0]["ts"] == 1756684800000
    assert righe[0]["open"] == Decimal("108246.36")
    assert righe[-1]["ts"] == 1756684800000 + 23 * 3_600_000
    assert all(r["n_minuti"] == 60 for r in righe)
    assert all(r["low"] <= r["open"] <= r["high"] and r["low"] <= r["close"] <= r["high"] for r in righe)


def test_periodo_semiaperto_al_minuto(repo):
    righe = repo.barre("BTC", 1, "2025-09-01 00:00", "2025-09-01 00:30")["BTC"]
    assert len(righe) == 30
    assert righe[0]["ts"] == 1756684800000
    assert righe[-1]["ts"] == 1756684800000 + 29 * 60_000
    assert all(1756684800000 <= r["ts"] < 1756684800000 + 30 * 60_000 for r in righe)


def test_bucket_incompleto_escluso(repo):
    righe = repo.barre("BTC", 60, "2025-09-01 00:30", "2025-09-01 02:00")["BTC"]
    # il bucket 00:00 ha solo 30 minuti nel periodo -> scartato; resta solo quello delle 01:00
    assert len(righe) == 1
    assert righe[0]["ts"] == 1756684800000 + 3_600_000


def test_rsi_avvio_dal_blocco(repo):
    righe = repo.rsi("BTC", 60, start="2025-09-01", end="2025-10-01")["BTC"]
    assert len(righe) == 720 - 14
    assert righe[0]["ts"] == 1756684800000 + 14 * 3_600_000
    assert 0.0 <= righe[0]["rsi"] <= 100.0


def test_indicatori_su_finestra_dopo_avvio(repo):
    for nome in ("bollinger", "stoch_rsi", "adx", "atr", "ema", "rendimenti"):
        righe = getattr(repo, nome)("BTC", 60, start="2025-09-10", end="2025-09-12")["BTC"]
        assert len(righe) == 48, nome
        assert righe[0]["ts"] == 1757462400000, nome
        assert all(set(r) - {"ts"} for r in righe)


def test_niente_sguardo_in_avanti(repo):
    """Il valore della barra t non cambia se si chiede un periodo che finisce a t+1."""
    corto = repo.ema("BTC", 60, start="2025-09-10 00:00", end="2025-09-10 06:00")["BTC"]
    lungo = repo.ema("BTC", 60, start="2025-09-01", end="2025-09-10 06:00")["BTC"]
    assert corto == lungo[-len(corto):]


def test_giornaliere_e_aggregato_minuti(repo):
    giorno = repo.giornaliere("TRX", "2022-06-10", "2022-06-11")["TRX"]
    assert len(giorno) == 1 and giorno[0]["source"] == "binance"
    minuti = repo.barre("TRX", 1, "2022-06-10", "2022-06-11")["TRX"]
    assert len(minuti) == 1440
    g = giorno[0]
    assert g["open"] == minuti[0]["open"] and g["close"] == minuti[-1]["close"]
    assert g["high"] == max(r["high"] for r in minuti)
    assert g["low"] == min(r["low"] for r in minuti)
    assert g["volume"] == sum(r["volume"] for r in minuti)


def test_caratteristiche_uguali_al_calcolo_diretto(repo):
    from ml_filter.features_single import SINGLE_FEATURE_NAMES, single_feature_rows

    caratteristiche = repo.caratteristiche("BTC", start="2025-09-01", end="2025-10-01",
                                           regime="laterale_calmo")["BTC"]
    barre = repo.barre("BTC", 60, "2025-09-01", "2025-10-01")["BTC"]
    indici, righe = single_feature_rows(barre, "laterale_calmo")
    attese = [{"ts": barre[i]["ts"], **riga} for i, riga in zip(indici, righe)]
    assert len(caratteristiche) == len(attese) == 696
    for a, b in zip(attese, caratteristiche):
        assert a["ts"] == b["ts"]
        for nome in SINGLE_FEATURE_NAMES:
            assert a[nome] == pytest.approx(b[nome], rel=1e-12, abs=1e-12), nome

    senza_regime = repo.caratteristiche("BTC", start="2025-09-10", end="2025-09-11")["BTC"]
    assert not any(k.startswith("regime_") for k in senza_regime[0])


def test_blocchi_e_lacune(repo):
    blocchi = repo.blocchi(["ADA"], 60)["ADA"]
    # il primo set storico sono 8 blocchi; dal 16/12/2026 CandleWriter scrive
    # candele dal vivo (fonte cryptocom_live) in giorni separati, che aprono
    # blocchi nuovi: qui contano solo quelli dentro il periodo storico
    storici = [b for b in blocchi if b[0] < _ms(_dt("2026-12-01"))]
    assert len(storici) == 8
    assert storici[0] == (1654041600000, _ms(_dt("2022-07-01")) - 1)
    lacune = repo.lacune(["ADA"], 60)
    assert lacune and lacune["ADA"][0][0] > storici[0][1]
