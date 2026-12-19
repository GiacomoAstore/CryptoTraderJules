"""Tabella di riepilogo del test giornaliero: per mese e per set (train / test), capitale a 20 slot.

Colonne (forma fissata da Mattia): Mese | Righe totali | Segnali totali | Segnali filtrati dal
modello | % successo modello | Accuratezza modello | Capitale delta %.

- Righe = righe del dataset nel mese; Segnali = occasioni di ingresso senza filtro (nella
  giornaliera il modello decide su ogni riga, quindi coincidono: non c'e' regola d'ingresso
  a incrocio di medie, vedi EVAL_STORY §23).
- Filtrati = segnali con p >= soglia; successo = quota di filtrati chiusi in guadagno netto
  costi; accuratezza = quota di righe in cui la previsione (compra / non compra) = realta'.
- Capitale: portafoglio a --slot posizioni parallele (ogni slot = capitale/slot), netto costi.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from ml_filter.giornaliero import (  # noqa: E402
    ASSET_GIORNALIERI, FEATURE_GIORNALIERO, costruisci_dataset, dividi_train_validation,
)

CACHE = ROOT / "data" / "market" / "giornaliero" / "dataset.parquet"


def _dataset(usa_cache: bool) -> pd.DataFrame:
    if usa_cache and CACHE.exists():
        return pd.read_parquet(CACHE)
    return costruisci_dataset()


def _tabella(df: pd.DataFrame, prob: np.ndarray, soglia: float, costo_bps: float,
             slot: int) -> tuple[list[dict], dict]:
    d = df.copy()
    d["p"] = prob
    d["seg"] = d["p"] >= soglia
    d["netto"] = d["ret_next_bps"] - costo_bps
    d = d.sort_values(["data", "codice"])
    d["quota"] = np.where(d["seg"], d["netto"] / 10000.0 / slot, 0.0)
    giorni = d.groupby("data", as_index=False)["quota"].sum()
    giorni["equity"] = (1 + giorni["quota"]).cumprod()
    giorni["mese"] = giorni["data"].dt.to_period("M")
    d["mese"] = d["data"].dt.to_period("M")

    righe, eq0 = [], 1.0
    for m, g in d.groupby("mese"):
        f = g[g["seg"]]
        eq = float(giorni.loc[giorni["mese"] == m, "equity"].iloc[-1])
        righe.append({
            "mese": str(m), "righe": int(len(g)), "segnali": int(len(g)), "filtrati": int(len(f)),
            "successo": float((f["netto"] > 0).mean()) if len(f) else None,
            "accuratezza": float(((g["p"] >= soglia).astype(int) == g["y"]).mean()),
            "capitale_delta": eq / eq0 - 1,
        })
        eq0 = eq
    tot_f = d[d["seg"]]
    totale = {
        "mese": "Totale", "righe": int(len(d)), "segnali": int(len(d)),
        "filtrati": int(len(tot_f)),
        "successo": float((tot_f["netto"] > 0).mean()) if len(tot_f) else None,
        "accuratezza": float(((d["p"] >= soglia).astype(int) == d["y"]).mean()),
        "capitale_delta": float(giorni["equity"].iloc[-1] - 1),
    }
    return righe, totale


def _markdown(mesi: list[dict], tot: dict) -> str:
    def pct(x: float | None) -> str:
        return "—" if x is None else f"{x * 100:.1f}%".replace(".", ",")

    out = ["| Mese | Righe | Segnali | Filtrati | % successo | Acc. | Cap. Δ% |",
           "|---|---:|---:|---:|---:|---:|---:|"]
    for r in mesi:
        out.append(f"| {r['mese']} | {r['righe']} | {r['segnali']} | {r['filtrati']} | "
                   f"{pct(r['successo'])} | {pct(r['accuratezza'])} | "
                   f"{r['capitale_delta'] * 100:+.1f}% |".replace(".", ","))
    out.append(f"| **Totale** | **{tot['righe']}** | **{tot['segnali']}** | **{tot['filtrati']}** | "
               f"**{pct(tot['successo'])}** | **{pct(tot['accuratezza'])}** | "
               f"**{tot['capitale_delta'] * 100:+.1f}%** |".replace(".", ","))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train-fino", default="2022-12-31")
    ap.add_argument("--validation-da", default="2023-01-01")
    ap.add_argument("--soglia", type=float, default=0.55)
    ap.add_argument("--costo-bps", type=float, default=4.0)
    ap.add_argument("--slot", type=int, default=20, help="acquisti paralleli (posizioni)")
    ap.add_argument("--alberi", type=int, default=300)
    ap.add_argument("--profondita", type=int, default=8)
    ap.add_argument("--foglia", type=int, default=200)
    ap.add_argument("--out", default="reports/tabella_riepilogo_giornaliero.json")
    ap.add_argument("--usa-cache", action="store_true")
    args = ap.parse_args(argv)

    ds = _dataset(args.usa_cache)
    tr, va = dividi_train_validation(ds, args.train_fino, args.validation_da)
    clf = RandomForestClassifier(n_estimators=args.alberi, max_depth=args.profondita,
                                 min_samples_leaf=args.foglia, max_features="sqrt",
                                 random_state=42, n_jobs=-1)
    clf.fit(tr[FEATURE_GIORNALIERO].to_numpy(np.float32), tr["y"].to_numpy())
    p_tr = clf.predict_proba(tr[FEATURE_GIORNALIERO].to_numpy(np.float32))[:, 1]
    p_va = clf.predict_proba(va[FEATURE_GIORNALIERO].to_numpy(np.float32))[:, 1]

    mesi_tr, tot_tr = _tabella(tr, p_tr, args.soglia, args.costo_bps, args.slot)
    mesi_va, tot_va = _tabella(va, p_va, args.soglia, args.costo_bps, args.slot)

    res = {
        "parametri": {"train_fino": args.train_fino, "validation_da": args.validation_da,
                      "soglia": args.soglia, "costo_bps": args.costo_bps, "slot": args.slot,
                      "alberi": args.alberi, "profondita": args.profondita, "foglia": args.foglia,
                      "asset": ASSET_GIORNALIERI, "feature": FEATURE_GIORNALIERO},
        "train": {"mesi": mesi_tr, "totale": tot_tr},
        "test": {"mesi": mesi_va, "totale": tot_va},
    }
    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

    print("TRAIN (totale):", json.dumps(tot_tr, ensure_ascii=False))
    print(_markdown(mesi_va, tot_va))
    print(f"\nscritto {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
