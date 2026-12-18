"""Strategia giornaliera su indici e commodity: Random Forest sul giorno successivo.

Addestra su tutto lo storico fino a ``--train-fino`` (meno l'ultima riga per embargo)
e valuta fuori campione dal ``--validation-da`` (mai visto in addestramento).

Il trade: se il modello da' p >= soglia per "domani sale", si compra al close di t e si
vende al close di t+1. Costo: ``--costo-bps`` per giro (tutti e due i lati insieme).

Uso:
  python scripts/valuta_giornaliero.py --train-fino 2022-12-31 --validation-da 2023-01-01
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import roc_auc_score

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from ml_filter.giornaliero import (  # noqa: E402
    ASSET_GIORNALIERI, FEATURE_GIORNALIERO, costruisci_dataset, dividi_train_validation,
)

CACHE = ROOT / "data" / "market" / "giornaliero" / "dataset.parquet"
CACHE_META = CACHE.with_suffix(".meta.json")


def _impronta() -> str:
    """Impronta di codice e colonne: se cambia, la cache parquet e' stantia."""
    sorgente = (ROOT / "signal_engine" / "ml_filter" / "giornaliero.py").read_bytes()
    testo = hashlib.sha256(sorgente).hexdigest()[:16] + "|" + ",".join(FEATURE_GIORNALIERO)
    return hashlib.sha256(testo.encode()).hexdigest()[:16]


def _carica_dataset(usa_cache: bool) -> pd.DataFrame:
    impronta = _impronta()
    if usa_cache and CACHE.exists() and CACHE_META.exists():
        meta = json.loads(CACHE_META.read_text(encoding="utf-8"))
        if meta.get("impronta") == impronta:
            return pd.read_parquet(CACHE)
    ds = costruisci_dataset()
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    ds.to_parquet(CACHE, index=False)
    CACHE_META.write_text(json.dumps({
        "impronta": impronta, "righe": len(ds), "colonne": list(ds.columns),
        "generato": datetime.now().isoformat(timespec="seconds"),
    }, indent=2), encoding="utf-8")
    return ds


def _metriche(y_true: np.ndarray, prob: np.ndarray, ret_bps: np.ndarray,
              soglia: float, costo_bps: float) -> dict:
    """Statistiche dei segnali e dei trade a soglia data (E, vincenti, PF, somma bps)."""
    out: dict = {"righe": int(len(y_true))}
    if len(y_true) == 0:
        return out
    netto_tutti = ret_bps - costo_bps
    out["base_rate"] = float(y_true.mean())
    out["pred_up_rate"] = float((prob >= soglia).mean())
    out["accuracy"] = float(((prob >= soglia).astype(int) == y_true).mean())
    out["auc"] = float(roc_auc_score(y_true, prob)) if len(set(y_true.tolist())) > 1 else None
    segnali = prob >= soglia
    n = int(segnali.sum())
    out["segnali"] = n
    if n:
        r = ret_bps[segnali]
        netto = netto_tutti[segnali]
        perdite = float(-netto[netto <= 0].sum())
        out.update({
            "e_lordo_bps": float(r.mean()),
            "e_netto_bps": float(netto.mean()),
            "win_rate": float((netto > 0).mean()),
            "profit_factor": float(netto[netto > 0].sum() / perdite) if perdite > 0 else None,
            "somma_bps": float(netto.sum()),
            "somma_lorda_bps": float(r.sum()),
        })
    out["e_tutti_netto_bps"] = float(netto_tutti.mean())
    out["somma_tutti_netto_bps"] = float(netto_tutti.sum())
    return out


def _per_anno(df: pd.DataFrame, prob: np.ndarray, soglia: float, costo_bps: float) -> list[dict]:
    righe = []
    anno = df["data"].dt.year.to_numpy()
    for a in sorted(set(anno.tolist())):
        m = anno == a
        r = df.loc[m, "ret_next_bps"].to_numpy()
        y = df.loc[m, "y"].to_numpy()
        p = prob[m]
        seg = p >= soglia
        n = int(seg.sum())
        righe.append({
            "anno": int(a), "righe": int(m.sum()),
            "auc": float(roc_auc_score(y, p)) if len(set(y.tolist())) > 1 else None,
            "segnali": n,
            "e_netto_bps": float((r[seg] - costo_bps).mean()) if n else None,
            "e_tutti_netto_bps": float((r - costo_bps).mean()),
        })
    return righe


def _per_asset(df: pd.DataFrame, prob: np.ndarray, soglia: float, costo_bps: float) -> list[dict]:
    righe = []
    for cod in sorted(df["codice"].unique()):
        m = (df["codice"] == cod).to_numpy()
        r = df.loc[m, "ret_next_bps"].to_numpy()
        y = df.loc[m, "y"].to_numpy()
        p = prob[m]
        seg = p >= soglia
        n = int(seg.sum())
        righe.append({
            "codice": cod, "righe": int(m.sum()),
            "auc": float(roc_auc_score(y, p)) if len(set(y.tolist())) > 1 else None,
            "segnali": n,
            "e_netto_bps": float((r[seg] - costo_bps).mean()) if n else None,
            "e_tutti_netto_bps": float((r - costo_bps).mean()),
        })
    return righe


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--train-fino", default="2022-12-31")
    ap.add_argument("--validation-da", default="2023-01-01")
    ap.add_argument("--soglia", type=float, default=0.55)
    ap.add_argument("--costo-bps", type=float, default=4.0, help="costo per giro completo")
    ap.add_argument("--alberi", type=int, default=300)
    ap.add_argument("--profondita", type=int, default=8)
    ap.add_argument("--foglia", type=int, default=200)
    ap.add_argument("--gap-massimo", type=int, default=4, help="oltre questo salto di calendario il trade si conta a parte")
    ap.add_argument("--out", default="reports/giornaliero_rf.json")
    ap.add_argument("--usa-cache", action="store_true", help="riusa il dataset parquet se l'impronta combacia")
    args = ap.parse_args(argv)

    ds = _carica_dataset(args.usa_cache)
    train, val = dividi_train_validation(ds, args.train_fino, args.validation_da)
    print(f"dataset: {len(ds)} righe ({ds['data'].min().date()} -> {ds['data'].max().date()}), "
          f"{ds['codice'].nunique()} strumenti")
    print(f"train: {len(train)} righe ({train['data'].min().date()} -> {train['data'].max().date()}) | "
          f"validation: {len(val)} righe ({val['data'].min().date()} -> {val['data'].max().date()})")

    Xtr = train[FEATURE_GIORNALIERO].to_numpy(dtype=np.float32)
    ytr = train["y"].to_numpy()
    Xva = val[FEATURE_GIORNALIERO].to_numpy(dtype=np.float32)
    yva = val["y"].to_numpy()

    clf = RandomForestClassifier(
        n_estimators=args.alberi, max_depth=args.profondita, min_samples_leaf=args.foglia,
        max_features="sqrt", random_state=42, n_jobs=-1,
    )
    clf.fit(Xtr, ytr)

    res: dict = {
        "parametri": {
            "alberi": args.alberi, "profondita": args.profondita, "foglia": args.foglia,
            "soglia": args.soglia, "costo_bps": args.costo_bps,
            "train_fino": args.train_fino, "validation_da": args.validation_da,
            "feature": FEATURE_GIORNALIERO, "asset": ASSET_GIORNALIERI,
        },
        "copertura": {
            "righe": int(len(ds)), "strumenti": int(ds["codice"].nunique()),
            "dal": str(ds["data"].min().date()), "al": str(ds["data"].max().date()),
            "train": {"righe": int(len(train)), "dal": str(train["data"].min().date()),
                      "al": str(train["data"].max().date())},
            "validation": {"righe": int(len(val)), "dal": str(val["data"].min().date()),
                           "al": str(val["data"].max().date())},
        },
    }

    p_tr = clf.predict_proba(Xtr)[:, 1]
    res["train"] = _metriche(ytr, p_tr, train["ret_next_bps"].to_numpy(), args.soglia, args.costo_bps)
    p_va = clf.predict_proba(Xva)[:, 1]
    res["validation"] = _metriche(yva, p_va, val["ret_next_bps"].to_numpy(), args.soglia, args.costo_bps)
    res["validation_per_anno"] = _per_anno(val, p_va, args.soglia, args.costo_bps)
    res["validation_per_asset"] = _per_asset(val, p_va, args.soglia, args.costo_bps)

    # trade con salto di calendario lungo (ponti, festivi): contati a parte
    seg_va = p_va >= args.soglia
    gap = val["gap_giorni"].to_numpy()
    lunghi = seg_va & (gap > args.gap_massimo)
    res["validation"]["segnali_gap_lungo"] = int(lunghi.sum())
    corti = seg_va & (gap <= args.gap_massimo)
    res["validation"]["segnali_gap_corto"] = int(corti.sum())
    res["validation"]["e_netto_bps_gap_corto"] = (
        float((val["ret_next_bps"].to_numpy()[corti] - args.costo_bps).mean()) if corti.any() else None)

    imp = sorted(zip(FEATURE_GIORNALIERO, clf.feature_importances_.tolist()), key=lambda x: -x[1])
    res["importanze_train"] = [{"feature": f, "importanza": round(v, 4)} for f, v in imp]

    out = Path(args.out)
    if not out.is_absolute():
        out = ROOT / out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")

    for split in ("train", "validation"):
        m = res[split]
        auc = f"{m['auc']:.3f}" if m["auc"] is not None else "  -  "
        print(f"\n[{split}] righe {m['righe']} | base {m['base_rate']:.1%} | pred-up {m['pred_up_rate']:.1%} "
              f"| acc {m['accuracy']:.1%} | AUC {auc}")
        if m.get("segnali"):
            pf = f"{m['profit_factor']:.2f}" if m.get("profit_factor") is not None else "  -  "
            print(f"   segnali {m['segnali']} | E netto {m['e_netto_bps']:.1f} bps (lordo {m['e_lordo_bps']:.1f}) "
                  f"| vincenti {m['win_rate']:.1%} | PF {pf} | somma {m['somma_bps']:.0f} bps")
        print(f"   comprare sempre: E netto {m['e_tutti_netto_bps']:.1f} bps, somma {m['somma_tutti_netto_bps']:.0f} bps")
    print(f"\ngap > {args.gap_massimo} giorni: {res['validation']['segnali_gap_lungo']} segnali su {res['validation']['segnali']}; "
          f"E netto sui soli gap corti: {res['validation']['e_netto_bps_gap_corto']}")
    print("\nanno  righe  AUC   segnali  E_netto  E_tutti")
    for r in res["validation_per_anno"]:
        auc = f"{r['auc']:.3f}" if r["auc"] is not None else "  -  "
        e = f"{r['e_netto_bps']:7.1f}" if r["e_netto_bps"] is not None else "      -"
        print(f"{r['anno']}  {r['righe']:5d}  {auc}  {r['segnali']:6d}  {e}  {r['e_tutti_netto_bps']:7.1f}")
    print("\nimportanze (dal train):", ", ".join(f"{i['feature']} {i['importanza']:.3f}" for i in res["importanze_train"][:10]))
    print(f"\nscritto {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
