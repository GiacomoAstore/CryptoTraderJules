"""Pin della strategia giornaliera: nessun futuro nelle feature, taglio onesto, macro point-in-time."""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from ml_filter.giornaliero import (  # noqa: E402
    COLONNE_MACRO, FEATURE_GIORNALIERO, _feature_asset, costruisci_dataset,
    dividi_train_validation,
)


def _candele(n: int = 420, seme: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seme)
    data = pd.bdate_range("2020-01-01", periods=n)
    close = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, n)))
    alto = close * (1 + rng.uniform(0, 0.01, n))
    basso = close * (1 - rng.uniform(0, 0.01, n))
    return pd.DataFrame({"data": data, "open": close * (1 + rng.normal(0, 0.003, n)),
                         "high": alto, "low": basso, "close": close,
                         "volume": rng.uniform(1e5, 5e5, n)})


def test_feature_non_guardano_avanti() -> None:
    """Le feature di t devono uscire identiche se si nascondono le candele successive."""
    g = _candele()
    piena = _feature_asset(g)
    parziale = _feature_asset(g.iloc[:300].reset_index(drop=True))
    for col in FEATURE_GIORNALIERO:
        if col in COLONNE_MACRO:
            continue
        a = piena[col].iloc[:300].to_numpy(dtype=float)
        b = parziale[col].to_numpy(dtype=float)
        assert np.allclose(np.nan_to_num(a, nan=-999.0), np.nan_to_num(b, nan=-999.0)), col


def test_taglio_senza_sovrapposizioni_e_embargo() -> None:
    righe = []
    for cod in ("a", "b"):
        for i in range(10):
            righe.append({"data": pd.Timestamp("2022-12-20") + pd.Timedelta(days=i),
                          "codice": cod, "y": 1, "ret_next_bps": 1.0})
    ds = pd.DataFrame(righe)
    tr, va = dividi_train_validation(ds, "2022-12-27", "2022-12-28")
    assert len(tr) == 2 * 7  # 20-26 dicembre per 2 codici (il 27 e' scartato dall'embargo)
    assert tr["data"].max() < va["data"].min()
    assert tr.groupby("codice")["data"].max().max() == pd.Timestamp("2022-12-26")
    assert len(va) == 2 * 2  # 28 e 29 dicembre
    with pytest.raises(ValueError):
        dividi_train_validation(ds, "2022-12-28", "2022-12-28")


def test_etichetta_e_macro_point_in_time() -> None:
    g = _candele(420)
    barre = pd.concat([g.assign(codice="x")], ignore_index=True)
    # macro pubblicata il 2021-06-10 con data 2021-06-01: prima del 10 non deve esistere
    macro = pd.DataFrame({
        "pubb": [pd.Timestamp("2021-06-10")] * 3,
        "vix": [20.0, 21.0, 22.0], "vix_chg_5": [0.0, 0.0, 0.0], "pendenza_10_2": [0.5] * 3,
        "dgs10_chg_20": [0.0] * 3, "fedfunds": [5.0] * 3, "cpi_yoy": [0.03] * 3,
        "unrate": [4.0] * 3,
    })
    ds = costruisci_dataset(barre=barre, macro=macro)
    assert len(ds) > 0
    assert (ds["data"] >= pd.Timestamp("2021-06-10") + pd.Timedelta(days=1)).all()
    # y e ret_next_bps coerenti fra loro
    assert ((ds["ret_next_bps"] > 0) == (ds["y"] == 1)).all()
    assert set(FEATURE_GIORNALIERO) <= set(ds.columns)
    assert "codice" not in FEATURE_GIORNALIERO
