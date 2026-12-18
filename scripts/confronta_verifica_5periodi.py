"""Confronto finale: risultati del sottoagente indipendente contro MarketDataRepository.

Il sottoagente (isolato, senza vedere questo codice) ha letto il DB FINANCE e
calcolato da zero candele e indicatori di 5 casi; qui si ricalcolano gli stessi
casi con `signal_engine.market_data` e si confronta riga per riga.

    python scripts/confronta_verifica_5periodi.py
    python scripts/confronta_verifica_5periodi.py --file reports/verifica_5periodi_sottoagente.json
    python scripts/confronta_verifica_5periodi.py --solo-miei     # calcola solo il lato repository
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "signal_engine"))

from market_data import MarketDataRepository  # noqa: E402

FILE_SOTTOAGENTE = ROOT / "reports" / "verifica_5periodi_sottoagente.json"
FILE_MIEI = ROOT / "reports" / "verifica_5periodi_repository.json"

#: stessi 5 casi dati al sottoagente: id, codice, minuti, start, end, metodi
CASI = [
    {"id": 1, "codice": "BTC", "minuti": 15, "start": "2023-10-10 00:00", "end": "2023-10-12 00:00",
     "metodi": ["rsi", "bollinger", "stoch_rsi"]},
    {"id": 2, "codice": "ETH", "minuti": 60, "start": "2025-09-15 00:00", "end": "2025-09-18 00:00",
     "metodi": ["adx", "atr", "ema"]},
    {"id": 3, "codice": "SOL", "minuti": 240, "start": "2025-09-10 00:00", "end": "2025-09-25 00:00",
     "metodi": ["rsi", "adx", "ema", "rendimenti"]},
    {"id": 4, "codice": "BTC", "minuti": 1440, "start": "2025-08-20 00:00", "end": "2025-09-10 00:00",
     "metodi": ["rsi", "bollinger", "ema", "rendimenti"]},
    {"id": 5, "codice": "ETH", "minuti": 4320, "start": "2026-01-01 00:00", "end": "2026-11-30 00:00",
     "metodi": ["ema", "rsi", "atr", "rendimenti"]},
]

COLONNE_CANDELA = ["open", "high", "low", "close", "volume"]


def calcola_miei(repo: MarketDataRepository) -> dict:
    """I 5 casi calcolati col repository."""
    fuori = []
    for caso in CASI:
        cod, minuti = caso["codice"], caso["minuti"]
        candele = repo.barre([cod], minuti, caso["start"], caso["end"]).get(cod, [])
        serie = {}
        for metodo in caso["metodi"]:
            righe = getattr(repo, metodo)([cod], minuti, start=caso["start"], end=caso["end"]).get(cod, [])
            serie[metodo] = righe
        fuori.append({
            "id": caso["id"], "codice": cod, "minuti": minuti,
            "start": caso["start"], "end": caso["end"],
            "candele": [{"ts": int(r["ts"]), **{c: float(r[c]) for c in COLONNE_CANDELA}} for r in candele],
            "serie": {m: [{"ts": int(r["ts"]), **{k: float(v) for k, v in r.items() if k != "ts"}}
                          for r in righe] for m, righe in serie.items()},
        })
    return {"casi": fuori}


def _scarto(a: float, b: float) -> float:
    return abs(a - b) / max(1.0, abs(a), abs(b))


def confronta_serie(attese: list[dict], mie: list[dict]) -> dict:
    """attese = sottoagente, mie = repository."""
    colonne = sorted({k for r in attese for k in r} - {"ts"})
    per_ts = {r["ts"]: r for r in mie}
    mancanti = [r["ts"] for r in attese if r["ts"] not in per_ts]
    in_piu = [r["ts"] for r in mie if r["ts"] not in {a["ts"] for a in attese}]
    scarto, diversi = 0.0, []
    for a in attese:
        m = per_ts.get(a["ts"])
        if m is None:
            continue
        for c in colonne:
            if c not in m or c not in a:
                diversi.append((a["ts"], c, "colonna assente"))
                continue
            d = _scarto(float(a[c]), float(m[c]))
            scarto = max(scarto, d)
            if d > 1e-9:
                diversi.append((a["ts"], c, a[c], m[c]))
    return {"sottoagente": len(attese), "repository": len(mie), "mancanti": len(mancanti),
            "in_piu": len(in_piu), "diversi": len(diversi), "scarto": scarto,
            "colonne": colonne, "esempi": diversi[:5]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(FILE_SOTTOAGENTE))
    ap.add_argument("--solo-miei", action="store_true")
    args = ap.parse_args()

    with MarketDataRepository() as repo:
        miei = calcola_miei(repo)
    FILE_MIEI.write_text(json.dumps(miei, indent=1), encoding="utf-8")
    print(f"lato repository salvato in {FILE_MIEI}")
    if args.solo_miei:
        return 0

    dati = json.loads(Path(args.file).read_text(encoding="utf-8"))
    per_id = {int(c["id"]): c for c in dati["casi"]}
    esiti: list[tuple[str, bool, str]] = []
    for caso in miei["casi"]:
        cid = caso["id"]
        loro = per_id.get(cid)
        nome = f"caso {cid}: {caso['codice']} {caso['minuti']}m {caso['start'][:10]}..{caso['end'][:10]}"
        if loro is None:
            esiti.append((nome, False, "caso assente nel file del sottoagente"))
            continue

        # candele
        sc = confronta_serie(loro.get("candele", []), caso["candele"])
        ok_candele = (sc["mancanti"] == 0 and sc["in_piu"] == 0 and sc["diversi"] == 0
                      and sc["sottoagente"] == sc["repository"] > 0)
        esiti.append((f"{nome} | candele {sc['sottoagente']}", ok_candele,
                      f"scarto max {sc['scarto']:.2e} mancanti {sc['mancanti']} in piu' {sc['in_piu']}"
                      + (f" esempi {sc['esempi']}" if sc["diversi"] else "")))

        # indicatori
        for metodo in caso["serie"]:
            loro_serie = (loro.get("serie") or {}).get(metodo)
            if loro_serie is None:
                esiti.append((f"{nome} | {metodo}", False, "metodo assente nel file del sottoagente"))
                continue
            sc = confronta_serie(loro_serie, caso["serie"][metodo])
            ok = (sc["mancanti"] == 0 and sc["in_piu"] == 0 and sc["diversi"] == 0
                  and sc["sottoagente"] == sc["repository"] > 0)
            esiti.append((f"{nome} | {metodo} {sc['sottoagente']}", ok,
                          f"scarto max {sc['scarto']:.2e}"
                          + (f" mancanti {sc['mancanti']} in piu' {sc['in_piu']}"
                             if sc["mancanti"] or sc["in_piu"] else "")
                          + (f" diversi {sc['diversi']} es. {sc['esempi']}" if sc["diversi"] else "")))

    larghezza = max(len(n) for n, _, _ in esiti) + 2
    for nome, ok, dettaglio in esiti:
        print(f"{'PASS' if ok else 'FAIL'}  {nome:<{larghezza}} {dettaglio}")
    falliti = sum(1 for _, ok, _ in esiti if not ok)
    print(f"\n{'PASS' if falliti == 0 else 'FAIL'}: {len(esiti) - falliti}/{len(esiti)} confronti uguali")
    return 0 if falliti == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
