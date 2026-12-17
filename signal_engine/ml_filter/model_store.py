"""Salvataggio e caricamento dei modelli Random Forest per regime.

Un file per regime in `models/`:
    <regime>.joblib   il RandomForestClassifier addestrato
    <regime>.json     metadati: mese di addestramento, righe, feature, iperparametri,
                      metriche, versione di scikit-learn usata al salvataggio
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import sklearn

DEFAULT_MODELS_DIR = Path(__file__).resolve().parent / "models"


class ModelStore:
    """Percorsi, scrittura atomica dei metadati e caricamento di un modello per regime."""

    def __init__(self, models_dir: str | Path | None = None):
        self.models_dir = Path(models_dir) if models_dir else DEFAULT_MODELS_DIR

    def model_path(self, regime: str) -> Path:
        return self.models_dir / f"{regime}.joblib"

    def metadata_path(self, regime: str) -> Path:
        return self.models_dir / f"{regime}.json"

    def exists(self, regime: str) -> bool:
        return self.model_path(regime).is_file() and self.metadata_path(regime).is_file()

    def available(self) -> list[str]:
        if not self.models_dir.is_dir():
            return []
        return sorted(
            p.stem for p in self.models_dir.glob("*.joblib")
            if self.metadata_path(p.stem).is_file()
        )

    def save(self, regime: str, model: Any, metadata: dict[str, Any]) -> Path:
        self.models_dir.mkdir(parents=True, exist_ok=True)
        meta = {
            **metadata,
            "regime": regime,
            "sklearn_version": sklearn.__version__,
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        joblib.dump(model, self.model_path(regime))
        self.metadata_path(regime).write_text(json.dumps(meta, indent=1), encoding="utf-8")
        return self.model_path(regime)

    def load(self, regime: str) -> tuple[Any, dict[str, Any]]:
        if not self.exists(regime):
            raise FileNotFoundError(
                f"modello RF '{regime}' assente in {self.models_dir}: "
                "addestrare prima con scripts/train_rf_filter.py"
            )
        model = joblib.load(self.model_path(regime))
        meta = json.loads(self.metadata_path(regime).read_text(encoding="utf-8"))
        return model, meta
