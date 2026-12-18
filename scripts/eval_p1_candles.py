"""
Test punto 1 — versione CORRETTA del timeframe lungo: EMA 5/13 calcolate sui CLOSE
delle candele (15m o 60m), non sui tick.

  python scripts/eval_p1_candles.py --tf 15 --sep 0,5,15,30 --workers 17
  python scripts/eval_p1_candles.py --tf 60 --sep 0,5,15,30 --workers 17

Differenza con eval_p1.py: la' la strategia originale (EMA sui tick) girava su barre
aggregate, quindi le EMA erano ancora su tick. Qui la classe EMACandleStrategy
aggiorna fast/slow una volta per candela col close, confronta col valore precedente
(crossover) e lo fa solo al primo tick della candela nuova. Il resto del percorso —
ingresso a pullback, TP/SL da ATR, filtro di mercato, fee e slippage — è identico a
eval_story (stesso run_strategy_trades), quindi i numeri sono confrontabili.

Costi: fee 0,0010 per lato (taker spot OKX Europe con conto X-Perps), slip 2 bps.
I ts delle candele aggregate sono riallineati ai bucket di --tf minuti, così il
confine di candela si legge da timestamp_ms // (tf*60000).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "signal_engine"))

import strategy  # noqa: E402
from indicators import ema_update  # noqa: E402
import eval_story as es  # noqa: E402
import strategy_eval as se  # noqa: E402

D = Decimal


class EMACandleStrategy(strategy.EMACrossoverStrategy):
    """EMA crossover su CLOSE di candele di tf_ms millisecondi, segnale al primo tick nuovo."""

    def __init__(self, params: dict):
        super().__init__(params)
        self.tf_ms = int(params["timeframe_min"]) * 60000
        self._bar_id: int | None = None
        self._last_close: D | None = None
        self._prev_fast: D | None = None
        self._prev_slow: D | None = None
        self._fast_ema: D | None = None
        self._slow_ema: D | None = None
        self._signalled_bar: int | None = None

    def generate_signal(self, tick: dict, context):
        bar_id = tick["timestamp_ms"] // self.tf_ms
        price = tick["price"]
        new_bar = self._bar_id is None or bar_id != self._bar_id
        if new_bar:
            if self._bar_id is not None and self._last_close is not None:
                close = self._last_close
                prev_f, prev_s = self._fast_ema, self._slow_ema
                self._prev_fast, self._prev_slow = prev_f, prev_s
                self._fast_ema = ema_update(close, self.fast_period, prev_f)
                self._slow_ema = ema_update(close, self.slow_period, prev_s)
            else:
                self._fast_ema = None
                self._slow_ema = None
            self._bar_id = bar_id
        # prezzo di riferimento dell'ultima candela chiusa: il close vero della candela,
        # non l'ultimo tick sintetico (che nel motore di prova sta al 92% del range)
        self._last_close = tick.get("bar_close", price)

        if self._fast_ema is None or self._slow_ema is None:
            return None
        if not new_bar or self._signalled_bar == bar_id:
            return None
        if price <= 0 or not self._book_ok(tick) or not self._max_spread_bps(tick):
            return None

        fast, slow = self._fast_ema, self._slow_ema
        sep_bps = abs(fast - slow) / price * D("10000")
        if sep_bps < self.min_separation_bps:
            return None
        if self._prev_fast is None or self._prev_slow is None:
            return None

        edge_bps = self._edge_bps(context, sep_bps)
        sig = None
        if self._prev_fast <= self._prev_slow and fast > slow:
            sig = self._signal(tick, "BUY", sep_bps / D("20"), tick["ask_price"], edge_bps)
        elif self._prev_fast >= self._prev_slow and fast < slow:
            sig = self._signal(tick, "SELL", sep_bps / D("20"), tick["bid_price"], edge_bps)
        if sig is not None:
            self._signalled_bar = bar_id
        return sig


def agg_bars(bars: list[dict], minutes: int) -> list[dict]:
    """Aggrega candele 1m in candele di <minutes> minuti, raggruppate per bucket reale del ts.

    Un minuto mancante fa sparire quel minuto dal suo bucket, non sposta i bucket
    successivi (prima si raggruppava per indice: con un buco i ts andavano alla deriva).
    """
    if minutes <= 1:
        return bars
    step = minutes * 60000
    blocchi: dict[int, list[dict]] = {}
    for b in bars:
        blocchi.setdefault(int(b["ts"]) // step, []).append(b)
    out = []
    for k in sorted(blocchi):
        chunk = sorted(blocchi[k], key=lambda b: int(b["ts"]))
        out.append({
            "open": chunk[0]["open"],
            "high": max(b["high"] for b in chunk),
            "low": min(b["low"] for b in chunk),
            "close": chunk[-1]["close"],
            "volume": sum(b["volume"] for b in chunk),
            "ts": k * step,
        })
    return out


def make_strategy(sep: str, tf_min: int):
    return EMACandleStrategy({
        "fast_period": 5, "slow_period": 13, "min_separation_bps": sep,
        "max_spread_bps": 8, "min_book_qty": 0.02, "weight": 1.2, "ab_variant": "B",
        "timeframe_min": tf_min,
    })


def worker(job: dict) -> dict:
    sym = job["sym"]
    t0 = time.perf_counter()
    cfg = se.load_config()
    fp = es.build_filter_params(cfg)
    bars, used = es.load_symbol_bars(Path(job["data_dir"]), sym, job["months"], job["max_bars"])
    if not bars:
        return {"symbol": sym, "bars": 0, "files": used, "seconds": 0.0, "results": []}
    bars = agg_bars(bars, job["tf_min"])
    out = []
    segs = [("", bars)]
    if job.get("halves"):
        mid = len(bars) // 2
        segs = [("_H1", bars[:mid]), ("_H2", bars[mid:])]
    for suffix, seg in segs:
        for sep in job["seps"]:
            strat = make_strategy(sep, job["tf_min"])
            trades = es.run_strategy_trades(strat, seg, sym, fp, D(job["fee"]), D(job["slip"]))
            key = f"EMA_CANDLE_{job['tf']}_sep{sep}{suffix}"
            m = se._metrics(trades, key)
            m.setdefault("sharpe", 0.0)
            m["key"] = key
            m["variant"] = f"candle{job['tf']}m/sep{sep}{suffix}"
            m["gross_win"] = float(sum(t.pnl_bps for t in trades if t.pnl_bps > 0)) if trades else 0.0
            m["gross_loss"] = float(abs(sum(t.pnl_bps for t in trades if t.pnl_bps <= 0))) if trades else 0.0
            m["wins"] = sum(1 for t in trades if t.pnl_bps > 0)
            out.append(m)
    return {"symbol": sym, "bars": len(bars), "files": used,
            "seconds": round(time.perf_counter() - t0, 1), "results": out}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=str(ROOT / "data" / "market" / "1m"))
    ap.add_argument("--symbols", default="all")
    ap.add_argument("--months", default=",".join(es.DEFAULT_MONTHS))
    ap.add_argument("--tf", default="15", choices=["15", "60"], help="timeframe in minuti")
    ap.add_argument("--sep", default="5,15,30")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--fee", default="0.0010")
    ap.add_argument("--slip", default="2")
    ap.add_argument("--max-bars", type=int, default=0)
    ap.add_argument("--out", default=str(ROOT / "reports" / "eval_p1_candles.json"))
    ap.add_argument("--fresh", action="store_true")
    ap.add_argument("--halves", action="store_true",
                    help="rifai il test su due metà del periodo (H1, H2)")
    args = ap.parse_args()

    tf_min = int(args.tf)
    seps = [s.strip() for s in args.sep.split(",") if s.strip()]
    data_dir = Path(args.data_dir)
    months = [m.strip() for m in args.months.split(",") if m.strip()]
    if args.symbols == "all":
        syms = sorted(p.name for p in data_dir.iterdir() if p.is_dir())
    else:
        syms = [s.strip() for s in args.symbols.split(",") if s.strip()]

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_tag = f"candle{tf_min}m|{args.fee}|{args.slip}|{','.join(seps)}"
    state: dict = {"params": {"months": months, "timeframe_min": tf_min, "seps": seps,
                              "fee": args.fee, "slip": args.slip}, "runs": {}}
    if out_path.exists() and not args.fresh:
        try:
            caricato = json.loads(out_path.read_text(encoding="utf-8"))
        except Exception:
            caricato = None
        if caricato is not None:
            if caricato.get("params") == state["params"]:
                state = caricato
            else:
                print("checkpoint con parametri diversi: riparto da capo "
                      f"(salvati {caricato.get('params')})", flush=True)
    done = state.setdefault("runs", {}).setdefault(cfg_tag, {})
    todo = [s for s in syms if s not in done]

    print(f"=== eval_p1_candles  EMA su close candele {tf_min}m  sep={seps}  fee={args.fee}/lato  "
          f"slip={args.slip}bps  coppie={len(syms)}  da fare={len(todo)} ===", flush=True)

    def save() -> None:
        out_path.write_text(json.dumps(state, indent=1), encoding="utf-8")

    if todo:
        t0 = time.perf_counter()
        with ProcessPoolExecutor(max_workers=max(1, min(args.workers, len(todo)))) as ex:
            futs = {ex.submit(worker, {"sym": s, "data_dir": str(data_dir), "months": months,
                                       "seps": seps, "tf": args.tf, "tf_min": tf_min,
                                       "fee": args.fee, "slip": args.slip,
                                       "halves": args.halves,
                                       "max_bars": args.max_bars}): s for s in todo}
            for fut in as_completed(futs):
                sym = futs[fut]
                try:
                    r = fut.result()
                except Exception as e:  # noqa: BLE001
                    print(f"[{sym}] ERRORE: {e!r}", flush=True)
                    continue
                done[sym] = r
                save()
                print(f"[{sym}] {r['bars']} candele {tf_min}m, {r['seconds']}s", flush=True)
                for m in r["results"]:
                    es.print_row(f"  {m['key']}", m)
        print(f"\ntempo: {round(time.perf_counter() - t0, 1)}s", flush=True)

    print(f"\n=== AGGREGATO candele {tf_min}m sep={seps} fee={args.fee} ===")
    # aggregato per chiave (sep), non per nome strategia
    def _sep_num(k: str) -> float:
        import re
        m = re.search(r"sep(\d+)", k)
        return float(m.group(1)) if m else 0.0
    keys = sorted({m["key"] for r in done.values() for m in r["results"]},
                  key=lambda k: (_sep_num(k), k))
    print(f"{'Chiave':<26} {'Trades':>6} {'E[bps]':>8} {'Win%':>7} {'PF':>6} {'MaxDD':>8}")
    print("-" * 80)
    agg_rows = []
    for k in keys:
        allm = [m for r in done.values() for m in r["results"] if m["key"] == k]
        tr = sum(m["trades"] for m in allm)
        if tr == 0:
            continue
        w = sum(m["trades"] * m["expectancy_bps"] for m in allm) / tr
        wr = sum(m["trades"] * m["win_rate"] for m in allm) / tr
        # PF e drawdown aggregati: perdite/vincite sommate tra simboli, non medie di PF
        gw = sum(m.get("gross_win", 0.0) for m in allm)
        gl = sum(m.get("gross_loss", 0.0) for m in allm)
        pf = gw / gl if gl > 0 else 999.0
        dd = max(m["max_dd_bps"] for m in allm)
        row = {"key": k, "trades": tr, "expectancy_bps": round(w, 2),
               "win_rate": round(wr, 1), "profit_factor": round(pf, 2), "max_dd_bps": dd}
        agg_rows.append(row)
        print(f"{k:<26} {tr:>6} {w:>8.2f} {wr:>7.1f} {pf:>6.2f} {dd:>8.1f}", flush=True)
    state.setdefault("aggregate", {})[cfg_tag] = agg_rows
    save()
    print(f"\nscritto {out_path}", flush=True)


if __name__ == "__main__":
    main()
