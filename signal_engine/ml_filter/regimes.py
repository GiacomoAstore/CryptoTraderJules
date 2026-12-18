"""Regimi di mercato del filtro Random Forest (un modello per regime).

Quattro regimi, uno per mese del PRIMO set di dati (addestramento):

    regime              mese train   mese validazione
    laterale_calmo      2025-09      2025-07
    alta_volatilita     2026-02      2024-04
    rialzo_pulito       2026-08      2023-10
    ribasso_violento    2026-11      2022-06

I mesi di validazione sono il SECONDO set, scaricato dopo (un mese per regime):
non devono mai entrare in addestramento.  L'isolamento e' strutturale:

* `regime_for_train_month` accetta SOLO i 4 mesi del primo set e solleva
  ValueError per qualunque altro mese (compresi i 4 di validazione);
* l'addestramento (`dataset.training_dataset`, `trainer.RandomForestTrainer`)
  risolve il mese passando la CHIAVE del regime a `regime(key).train_month`:
  non esiste un parametro per indirizzare un mese di validazione;
* la validazione (`regime_for_validation_month`) accetta solo il secondo set.

ATTENZIONE (metodo): il regime e' un'etichetta del MESE intero, decisa a mese
compiuto; nei dataset entra come colonna uno-a-uno `regime_*`. Non e'
calcolabile in tempo reale: in produzione va passato come assunzione manuale,
e le prestazioni misurate nei backtest possono essere ottimistiche rispetto a
un uso reale in cui il regime del mese non e' ancora noto.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Regime:
    key: str
    label: str
    train_month: str
    validation_month: str


REGIMES: tuple[Regime, ...] = (
    Regime("laterale_calmo", "Laterale calmo", "2025-09", "2025-07"),
    Regime("alta_volatilita", "Alta volatilita'", "2026-02", "2024-04"),
    Regime("rialzo_pulito", "Rialzo pulito", "2026-08", "2023-10"),
    Regime("ribasso_violento", "Ribasso violento", "2026-11", "2022-06"),
)

REGIME_KEYS: tuple[str, ...] = tuple(r.key for r in REGIMES)
TRAIN_MONTHS: dict[str, str] = {r.train_month: r.key for r in REGIMES}
VALIDATION_MONTHS: dict[str, str] = {r.validation_month: r.key for r in REGIMES}

_BY_KEY = {r.key: r for r in REGIMES}


def regime(key: str) -> Regime:
    """Regime dalla chiave (solleva KeyError se sconosciuta)."""
    try:
        return _BY_KEY[key]
    except KeyError:
        raise KeyError(f"regime sconosciuto '{key}'. Validi: {list(REGIME_KEYS)}") from None


def train_month(key: str) -> str:
    """Mese di addestramento di un regime (sempre e solo dal primo set)."""
    return regime(key).train_month


def regime_for_train_month(month: str) -> Regime:
    """Regime di un mese di addestramento; ogni altro mese e' rifiutato."""
    if month not in TRAIN_MONTHS:
        raise ValueError(
            f"mese '{month}' fuori dal set di addestramento {sorted(TRAIN_MONTHS)}: "
            "il primo test (con addestramento) non legge i mesi di validazione"
        )
    return regime(TRAIN_MONTHS[month])


def regime_for_validation_month(month: str) -> Regime:
    """Regime di un mese di validazione (secondo set, sola inferenza)."""
    if month not in VALIDATION_MONTHS:
        raise ValueError(
            f"mese '{month}' fuori dal set di validazione {sorted(VALIDATION_MONTHS)}: "
            "il test di validazione legge solo il secondo set"
        )
    return regime(VALIDATION_MONTHS[month])
