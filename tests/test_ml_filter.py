"""Test del filtro Random Forest per regime (signal_engine/ml_filter)."""
from __future__ import annotations

import sys
from decimal import Decimal
from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "signal_engine") not in sys.path:
    sys.path.insert(0, str(ROOT / "signal_engine"))

from ml_filter import (  # noqa: E402
    FEATURE_NAMES,
    CloseSeries,
    FilterDecision,
    LiveMLFilter,
    MLFilteredStrategy,
    ModelStore,
    RandomForestPredictor,
    TRAIN_MONTHS,
    VALIDATION_MONTHS,
    compute_features,
    feature_rows,
    regime_for_train_month,
    regime_for_validation_month,
)
from ml_filter.features import ema_series  # noqa: E402
from ml_filter.dataset import training_dataset  # noqa: E402


# ------------------------------------------------------------------ feature
def test_ema_series_none_before_period_and_converges():
    values = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0]
    ema = ema_series(values, 3)
    assert ema[0] is None and ema[1] is None
    assert ema[2] == pytest.approx(2.0)  # media dei primi 3
    assert ema[-1] > ema[2]


def test_features_no_lookahead():
    closes = [100 + (i % 7) + 0.1 * i for i in range(60)]
    full_idx, full = feature_rows(closes)
    t = 40
    cut_idx, cut = feature_rows(closes[: t + 1])
    assert cut_idx[-1] == t == full_idx[full_idx.index(t)]
    for name in FEATURE_NAMES:
        assert cut[-1][name] == pytest.approx(full[full_idx.index(t)][name])


def test_compute_features_requires_history():
    assert compute_features([100.0] * 5) is None
    feats = compute_features([100.0 + i for i in range(30)])
    assert feats is not None
    assert set(feats) == set(FEATURE_NAMES)
    # serie in salita: EMA corta sopra la lunga, trend rialzista
    assert feats["trend"] == 1.0
    assert feats["sep_bps"] > 0


# ------------------------------------------------------------------ serie
def test_close_series_closes_bar_on_new_bucket():
    s = CloseSeries(timeframe_minutes=60)
    hour = 3_600_000
    assert s.update(Decimal("100"), 0 * hour + 60_000) is False
    assert s.update(Decimal("101"), 0 * hour + 3_500_000) is False  # ultimo prezzo dell'ora 0
    assert s.update(Decimal("102"), 1 * hour + 5_000) is True  # chiude l'ora 0
    assert list(s.closes) == [101.0]


# ------------------------------------------------------------------ store
def _toy_model() -> tuple[RandomForestClassifier, np.ndarray, np.ndarray]:
    rng = np.random.default_rng(0)
    X = rng.normal(size=(200, len(FEATURE_NAMES))).astype(np.float32)
    y = (X[:, 2] > 0).astype(int)  # sep_bps decide la classe
    model = RandomForestClassifier(n_estimators=10, max_depth=3, random_state=0).fit(X, y)
    return model, X, y


def test_model_store_round_trip(tmp_path):
    store = ModelStore(tmp_path)
    assert store.available() == []
    model, _, _ = _toy_model()
    store.save("rialzo_pulito", model, {"features": list(FEATURE_NAMES), "train_month": "2026-08"})
    assert store.exists("rialzo_pulito")
    assert store.available() == ["rialzo_pulito"]
    loaded, meta = store.load("rialzo_pulito")
    assert meta["train_month"] == "2026-08"
    assert meta["sklearn_version"]
    assert hasattr(loaded, "predict_proba")
    with pytest.raises(FileNotFoundError):
        store.load("laterale_calmo")


def test_predictor_prob_and_decide(tmp_path):
    store = ModelStore(tmp_path)
    model, X, y = _toy_model()
    store.save("rialzo_pulito", model, {"features": list(FEATURE_NAMES)})
    predictor = RandomForestPredictor(store)

    up = {name: 2.0 for name in FEATURE_NAMES}  # sep_bps > 0 -> rialzo
    down = {name: -2.0 for name in FEATURE_NAMES}  # sep_bps < 0 -> ribasso
    assert predictor.prob_up("rialzo_pulito", up) > 0.5
    assert predictor.prob_up("rialzo_pulito", down) < 0.5

    assert predictor.decide("rialzo_pulito", "SELL", down).allowed is True  # solo il BUY
    assert predictor.decide("rialzo_pulito", "BUY", up).allowed is True
    veto = predictor.decide("rialzo_pulito", "BUY", down)
    assert veto.allowed is False and veto.verdict == "down" and veto.reason == "rf_down"
    # astensione: nessun regime o nessuna storia
    assert predictor.decide("", "BUY", down).verdict == "abstain"
    assert predictor.decide("rialzo_pulito", "BUY", None).verdict == "abstain"
    assert accuracy_score(y, model.predict(X)) >= 0.8


# ------------------------------------------------------------------ filtro
class _AlwaysBuy:
    """Strategia finta: emette BUY (o SELL) a ogni tick dopo la prima ora."""

    name = "AlwaysBuy"

    def __init__(self, direction: str = "BUY"):
        self.direction = direction
        self.calls = 0

    def generate_signal(self, tick, ctx):
        self.calls += 1
        if tick["timestamp_ms"] < 3_600_000:
            return None
        return type("Sig", (), {"direction": self.direction})()


class _StubPredictor:
    def __init__(self, allowed: bool):
        self.allowed = allowed
        self.seen: list = []

    def decide(self, regime, direction, features, threshold=0.5):
        self.seen.append((regime, direction, features, threshold))
        if features is None:
            return FilterDecision(True, None, "abstain", "no_features")
        return FilterDecision(self.allowed, 0.2 if not self.allowed else 0.8,
                              "down" if not self.allowed else "up",
                              "rf_down" if not self.allowed else "rf_up")


def _hourly_ticks(n_hours: int) -> list[dict]:
    ticks = []
    for h in range(n_hours):
        ticks.append({"price": Decimal(100 + h), "timestamp_ms": h * 3_600_000 + 1_000})
    return ticks


def test_filtered_strategy_vetoes_buy_and_keeps_sell():
    closes = [100.0 + i for i in range(40)]  # serie oraria finta
    inner = _AlwaysBuy("BUY")
    stub = _StubPredictor(allowed=False)
    strat = MLFilteredStrategy(inner, predictor=stub, regime="rialzo_pulito", bar_closes=closes)
    out = [strat.generate_signal(t, None) for t in _hourly_ticks(30)]
    assert inner.calls == 30
    assert strat.stats["buy"] == 29  # dal secondo tick in poi (il primo e' sotto l'ora 1)
    # le prime ore non hanno storia sufficiente per le EMA (slow_period=13): astensione
    assert strat.stats["abstain"] == 13
    assert strat.stats["vetoed"] == strat.stats["buy"] - strat.stats["abstain"] == 16
    # astensione = il segnale passa; dalla 14a ora in poi il BUY viene scartato
    assert all(s is not None for s in out[1:14])
    assert all(s is None for s in out[14:])
    assert strat.name == "AlwaysBuy"  # il nome della strategia interna resta

    sell = MLFilteredStrategy(_AlwaysBuy("SELL"), predictor=stub, regime="rialzo_pulito", bar_closes=closes)
    kept = [sell.generate_signal(t, None) for t in _hourly_ticks(5)]
    assert sell.stats["vetoed"] == 0
    assert kept[-1] is not None and kept[-1].direction == "SELL"


def test_filtered_strategy_abstains_without_history():
    stub = _StubPredictor(allowed=False)
    strat = MLFilteredStrategy(_AlwaysBuy("BUY"), predictor=stub, regime="rialzo_pulito",
                               bar_closes=[100.0 + i for i in range(5)])
    strat.generate_signal(_hourly_ticks(3)[-1], None)
    assert strat.stats["abstain"] == 1 and strat.stats["vetoed"] == 0


def test_live_filter_observe_and_veto():
    stub = _StubPredictor(allowed=False)
    live = LiveMLFilter(predictor=stub, regime="laterale_calmo")
    # 20 ore di tick: chiude 19 barre orarie
    for t in _hourly_ticks(20):
        live.observe("BTCUSDT", t["price"], t["timestamp_ms"])
    assert len(live.series("BTCUSDT").closes) == 19
    assert live.veto("BTCUSDT", "SELL").allowed is True
    decision = live.veto("BTCUSDT", "BUY")
    assert decision.allowed is False
    assert live.stats == {"checked": 1, "vetoed": 1, "abstain": 0}
    assert stub.seen[0][0] == "laterale_calmo" and stub.seen[0][1] == "BUY"


# ------------------------------------------------------------------ isolamento
def test_train_and_validation_months_are_disjoint():
    assert set(TRAIN_MONTHS).isdisjoint(VALIDATION_MONTHS)
    assert sorted(TRAIN_MONTHS) == ["2025-09", "2026-02", "2026-08", "2026-11"]
    assert sorted(VALIDATION_MONTHS) == ["2022-06", "2023-10", "2024-04", "2025-07"]


def test_train_resolver_refuses_validation_month():
    for month in VALIDATION_MONTHS:
        with pytest.raises(ValueError):
            regime_for_train_month(month)
        with pytest.raises(KeyError):
            training_dataset(month)  # non e' una chiave di regime: nessun mese da passare


def test_validation_resolver_refuses_train_month():
    for month in TRAIN_MONTHS:
        with pytest.raises(ValueError):
            regime_for_validation_month(month)


# ------------------------------------------------------------------ signal engine
class _DummyRedis:
    async def get(self, key):
        return None


@pytest.mark.skipif(not ModelStore().exists("laterale_calmo"),
                    reason="modelli RF non addestrati in signal_engine/ml_filter/models")
def test_signal_engine_wires_ml_filter_from_config():
    from signal_engine.main import SignalEngine

    engine = SignalEngine(_DummyRedis())
    engine._setup_ml_filter({"ml_filter": {"enabled": False, "regime": "laterale_calmo"}})
    assert engine.ml_filter is None
    engine._setup_ml_filter({"ml_filter": {"enabled": True, "regime": ""}})
    assert engine.ml_filter is None
    engine._setup_ml_filter({"ml_filter": {"enabled": True, "regime": "laterale_calmo"}})
    assert engine.ml_filter is not None
    assert engine.ml_filter.regime == "laterale_calmo"
    engine._setup_ml_filter({"ml_filter": {"enabled": True, "regime": "regime_inesistente"}})
    assert engine.ml_filter is None  # modello assente: filtro inattivo, non crash


def test_config_schema_accepts_ml_filter_block():
    from validate_config import validate_config_dict

    cfg = validate_config_dict({
        "strategies": [{"name": "EMACrossoverStrategy", "variant_a": {"fast_period": 5, "slow_period": 13}}],
        "ml_filter": {"enabled": True, "regime": "rialzo_pulito", "threshold": 0.45},
    })
    assert cfg.ml_filter.enabled is True and cfg.ml_filter.threshold == 0.45
    with pytest.raises(Exception):
        validate_config_dict({
            "strategies": [{"name": "EMACrossoverStrategy", "variant_a": {"fast_period": 5, "slow_period": 13}}],
            "ml_filter": {"enabled": True, "regime": "sconosciuto"},
        })
