"""Filtro Random Forest a tre uscite sul bias di escursione (orizzonte 3 giorni).

Tre ``RandomForestClassifier`` (uno per caso, chiavi ``escursione3g_caso2``,
``escursione3g_caso3``, ``escursione3g_specchio``) sulle stesse 36 colonne della
tabella proposta (senza le colonne ``regime_*``, tolte il 18/12/2026).
L'orizzonte e' ``dataset_escursione.ORE_ORIZZONTE`` = 72 ore; i modelli a un'ora
(``escursione_<caso>``) restano su disco e non vengono sovrascritti.

Etichette (dalla finestra [t1, t1+72h), P = prezzo a t1, M = max, m = min):

    caso2    = 1 se il bias di escursione > 1/3   (salita > 2x discesa)
    caso3    = 1 se il bias di escursione > 1/2   (salita > 3x discesa)
    specchio = 1 se il bias di escursione < -1/3  (discesa > 2x salita)

Regola d'ingresso (come le altre forme): un BUY passa solo se
P(caso) >= soglia; i SELL passano sempre; senza feature il filtro si astiene e
lascia passare il segnale.  Attenzione: con etichetta a 72 ore la previsione
copre un orizzonte piu' lungo della vita tipica di un trade: il filtro diventa
un filtro di contesto (direzione di fondo), non sull'esito del singolo trade.
"""
from __future__ import annotations

from typing import Any

from .dataset_escursione import CASI, ORE_ORIZZONTE, SOGLIE
from .model_store import ModelStore
from .predictor import FilterDecision
from .proposta import ORA_MS, PROPOSTA_FEATURE_NAMES

#: chiave del modello in ``ModelStore`` per ciascun caso (serie a 3 giorni)
MODEL_KEYS: dict[str, str] = {c: f"escursione3g_{c}" for c in CASI}
#: colonne in ingresso = le 36 della tabella proposta (senza regime)
ESCURSIONE_FEATURE_NAMES: tuple[str, ...] = PROPOSTA_FEATURE_NAMES


class EscursionePredictor:
    """I tre modelli (una chiave per caso), sola inferenza."""

    def __init__(self, store: ModelStore | None = None):
        self.store = store or ModelStore()
        self._loaded: dict[str, tuple[Any, dict[str, Any]]] = {}

    def model(self, caso: str) -> tuple[Any, dict[str, Any]]:
        if caso not in MODEL_KEYS:
            raise KeyError(f"caso sconosciuto '{caso}'. Validi: {list(CASI)}")
        if caso not in self._loaded:
            try:
                self._loaded[caso] = self.store.load(MODEL_KEYS[caso])
            except FileNotFoundError as e:
                raise FileNotFoundError(
                    f"modello '{MODEL_KEYS[caso]}' assente in {self.store.models_dir}: "
                    f"esegui scripts/train_rf_escursione.py --cases {caso}"
                ) from e
        return self._loaded[caso]

    def validate(self, caso: str, features: dict[str, float]) -> None:
        """Controllo PRIMA delle simulazioni: il modello esiste e le sue colonne ci sono.

        Serve a far fallire subito, con un messaggio chiaro, se la chiave
        ``escursione3g_<caso>`` contiene un modello con un set di colonne diverso
        da quello delle righe o se il file manca.
        """
        _model, meta = self.model(caso)
        cols = meta.get("features") or list(ESCURSIONE_FEATURE_NAMES)
        mancanti = [c for c in cols if c not in features]
        if mancanti:
            raise ValueError(
                f"modello {MODEL_KEYS[caso]}: {len(mancanti)} colonne assenti dalla riga "
                f"(es. {mancanti[:3]})")

    def prob(self, caso: str, features: dict[str, float]) -> float:
        """Probabilita' che il caso (bias oltre la soglia) si verifichi."""
        model, meta = self.model(caso)
        cols = meta.get("features") or list(ESCURSIONE_FEATURE_NAMES)
        try:
            row = [[float(features[c]) for c in cols]]
        except KeyError as e:
            raise KeyError(
                f"colonna '{e.args[0]}' assente dalla riga di feature "
                f"({len(cols)} attese dal modello {MODEL_KEYS[caso]})") from e
        proba = model.predict_proba(row)[0]
        classes = list(model.classes_)
        return float(proba[classes.index(1)]) if 1 in classes else 0.0

    def decide(
        self,
        caso: str,
        direction: str,
        features: dict[str, float] | None,
        threshold: float = 0.5,
    ) -> FilterDecision:
        """BUY ammesso se P(caso) >= soglia; SELL passa sempre."""
        if direction != "BUY":
            return FilterDecision(True, None, "up", "not_buy")
        if features is None:
            return FilterDecision(True, None, "abstain", "no_features")
        p = self.prob(caso, features)
        if p < float(threshold):
            return FilterDecision(False, p, "down", f"{caso}_sotto_soglia")
        return FilterDecision(True, p, "up", f"{caso}_sopra_soglia")


class EscursioneFilteredStrategy:
    """Decoratore di strategia: lascia passare il BUY solo se il caso e' probabile.

    ``features_by_ts`` e' ``{ts: riga}`` sulle candele orarie chiuse (ts = inizio
    della barra), come restituito da ``MarketDataRepository.caratteristiche_proposta``.
    Al tick della barra k (in corso) l'ultima candela chiusa e' k-1.
    """

    def __init__(
        self,
        inner: Any,
        features_by_ts: dict[int, dict[str, float]],
        caso: str = "caso2",
        predictor: EscursionePredictor | None = None,
        threshold: float = 0.5,
        timeframe_minutes: int = 60,
    ):
        if caso not in MODEL_KEYS:
            raise KeyError(f"caso sconosciuto '{caso}'. Validi: {list(CASI)}")
        self.inner = inner
        self.name = getattr(inner, "name", inner.__class__.__name__)
        self.caso = caso
        self.threshold = float(threshold)
        self.predictor = predictor or EscursionePredictor()
        if int(timeframe_minutes) > 60:
            raise ValueError("il filtro escursione legge righe orarie: timeframe_minutes <= 60")
        # le righe di feature sono orarie: la chiave e' sempre l'ora, cosi' anche
        # con tf=15 si usa l'ultima ora chiusa (bucket intermedio -> astensione)
        self._by_hour: dict[int, dict[str, float]] = {
            int(ts) // ORA_MS: riga for ts, riga in features_by_ts.items()
        }
        self.stats: dict[str, int] = {"signals": 0, "buy": 0, "vetoed": 0, "abstain": 0}

    def generate_signal(self, tick: dict, context: Any):
        sig = self.inner.generate_signal(tick, context)
        if sig is None:
            return None
        self.stats["signals"] += 1
        if sig.direction != "BUY":
            return sig
        self.stats["buy"] += 1
        ora = int(tick["timestamp_ms"]) // ORA_MS
        feats = self._by_hour.get(ora - 1)
        decision = self.predictor.decide(self.caso, "BUY", feats, self.threshold)
        if decision.verdict == "abstain":
            self.stats["abstain"] += 1
        if not decision.allowed:
            self.stats["vetoed"] += 1
            return None
        return sig

    def __getattr__(self, item: str):
        return getattr(self.inner, item)


def etichetta_descrizione(caso: str) -> str:
    """Frase breve che descrive il caso (per report e docstring)."""
    if caso == "caso2":
        return f"bias di escursione > 1/3 (salita > 2x discesa delle {ORE_ORIZZONTE} ore dopo t1)"
    if caso == "caso3":
        return f"bias di escursione > 1/2 (salita > 3x discesa delle {ORE_ORIZZONTE} ore dopo t1)"
    if caso == "specchio":
        return f"bias di escursione < -1/3 (discesa > 2x salita delle {ORE_ORIZZONTE} ore dopo t1)"
    raise KeyError(f"caso sconosciuto '{caso}'")


def soglia_descrizione(caso: str) -> str:
    op, soglia = SOGLIE[caso]
    return f"bias {op} {soglia:.4f}"
