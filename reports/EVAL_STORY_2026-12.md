# Backtest storico — eval_story

**Progetto:** CryptoTraderJules (`C:\\Users\\matti\\projects\\cryptotraderjules`)
**Data:** 17 dicembre 2026
**Autore:** Mattia (con assistente Hermes)
**Script:** `scripts/eval_story.py` (parallelo a `scripts/strategy_eval.py`, che resta invariato)
**Dati grezzi:** `reports/eval_story_results.json`

## 1. Obiettivo

Verificare le strategie del `signal_engine` su uno storico vero di 4 mesi e 17 coppie,
scelti per coprire quattro regimi di mercato distinti, con commissioni realistiche.
Il test online (`strategy_eval.py`) copre solo 300 candele 1m (5 ore) di una coppia:
non basta per giudicare nulla.

## 2. Dati

Fonte: **Binance Vision** (file ufficiali mensili `klines`, candele 1m).
Cartella: `data/market/1m/<COPPIA>/<COPPIA>-1m-<MESE>.zip` (esclusa da Git in locale via `.git/info/exclude`).
Contenuto: 68 file zip, 106,0 MB, senza intestazione (12 colonne: open_time, o, h, l, c, volume, close_time, ...).

| Mese | Regime (BTC/USDT, 1d) | Rend. mese | Vol. giorn. | MaxDD | Escursione hi-lo |
|---|---|---:|---:|---:|---:|
| 2025-09 | Laterale calmo | +5,4% | 1,27% | -6,9% | 9,9% |
| 2026-02 | Alta volatilita' | -14,9% | 4,24% | -20,1% | 32,4% |
| 2026-08 | Rialzo pulito | +25,0% | 2,22% | -3,2% | 30,8% |
| 2026-11 | Ribasso violento | -23,2% | 2,34% | -26,8% | 47,3% |

Coppie (17): ADA, APT, ATOM, AVAX, BCH, BTC, DOGE, DOT, ETH, LINK, LTC, NEAR, SOL, TRX, UNI, XLM, XRP (tutte quotate in USDT).

Quantita': 171.360 candele per coppia (4 x 43.200 attese, -0,8% di buchi), **2.913.120 barre totali**.

## 3. Metodologia

1. **Caricamento**: `load_zip_bars()` legge ogni zip in memoria come dict con `Decimal`
   (open, high, low, close, volume) + `ts` in millisecondi; i 4 mesi di una coppia sono
   concatenati in ordine cronologico (una coppia per volta: ~186 MB in RAM).
2. **Microstruttura**: ogni candela 1m e' espansa in **12 tick sintetici** (`bar_to_ticks`,
   la stessa funzione del test online): prezzo interpolato linearmente da low a high,
   spread 0,5 bps, lato BUY se prezzo >= open.
3. **Strategie**: le 4 di `build_strategies(cfg)` — EMACrossover A, EMACrossover B,
   MomentumBurst A, MomentumBurst B.
4. **Filtro di mercato**: `passes_market_filters(snapshot, filter_params, expected_edge_bps)`
   con i parametri del config (`signal_filters`): spread <= 10 bps, ATR% in [6, 250] bps,
   chop ratio <= 5,5, edge >= 2,5 x commissioni e >= 12 bps.
   Il blocco `FilterParams` e' duplicato in `eval_story.py` (l'originale non e' toccato).
5. **Uscita**: stop loss 1,8 ATR, take profit 3,5 ATR, chiusura a fine giornata (`EOD`).
6. **Costi**: commissione **0,12% per lato** (taker Crypto.com Livello 1) = 24 bps round trip,
   piu' slippage 2 bps per lato = **28 bps per operazione**.
7. **Metrica**: `_metrics(trades)` di `strategy_eval.py` — E[bps] per operazione,
   win rate, profit factor, Sharpe, MaxDD (in bps).
8. **Aggregato**: media di E ponderata sui trade, win rate e PF sommati su tutte le coppie;
   MaxDD = massimo per coppia (non cumulato).

## 4. Esecuzione

```
python scripts/eval_story.py --workers 10
```
Durata: **3.107,7 s (51,8 min)** su 10 processi (20 core, 31,7 GB RAM).
Tempo per coppia: 1.299-1.810 s (media ~1.550 s).
Ripresa: il JSON fa da checkpoint, un riavvio salta le coppie gia' fatte.

## 5. Risultati

### 5.1 EMACrossover A

| Coppia | Trade | E [bps] | Win % | PF | Sharpe | MaxDD [bps] |
|---|---:|---:|---:|---:|---:|---:|
| ADAUSDT | 9694 | -28.30 | 19.8 | 0.14 | -81.4 | 274315 |
| APTUSDT | 10874 | -29.09 | 20.0 | 0.15 | -84.4 | 316347 |
| ATOMUSDT | 8784 | -27.60 | 18.3 | 0.13 | -81.3 | 242475 |
| AVAXUSDT | 9380 | -29.21 | 19.5 | 0.14 | -81.3 | 273947 |
| BCHUSDT | 7001 | -27.65 | 18.1 | 0.15 | -65.5 | 193598 |
| BTCUSDT | 4530 | -27.49 | 15.8 | 0.11 | -64.3 | 124508 |
| DOGEUSDT | 8681 | -27.47 | 20.2 | 0.16 | -71.5 | 238486 |
| DOTUSDT | 11182 | -30.14 | 16.9 | 0.12 | -97.6 | 336970 |
| ETHUSDT | 6061 | -27.55 | 18.6 | 0.15 | -60.3 | 166977 |
| LINKUSDT | 10022 | -29.30 | 18.3 | 0.13 | -89.2 | 293638 |
| LTCUSDT | 7216 | -28.57 | 16.2 | 0.11 | -80.5 | 206126 |
| NEARUSDT | 11635 | -28.25 | 22.3 | 0.18 | -80.3 | 328652 |
| SOLUSDT | 8368 | -27.46 | 20.0 | 0.15 | -72.9 | 229839 |
| TRXUSDT | 836 | -27.43 | 9.9 | 0.06 | -30.1 | 22973 |
| UNIUSDT | 10865 | -26.76 | 22.7 | 0.20 | -71.6 | 290710 |
| XLMUSDT | 9002 | -27.82 | 18.7 | 0.13 | -83.2 | 250431 |
| XRPUSDT | 8097 | -28.26 | 19.4 | 0.16 | -69.6 | 228834 |
| **TOTALE** | **142228** | **-28.26** | **19.2** | **0.15** | n.d. | 336970 |

### 5.2 EMACrossover B

| Coppia | Trade | E [bps] | Win % | PF | Sharpe | MaxDD [bps] |
|---|---:|---:|---:|---:|---:|---:|
| ADAUSDT | 4630 | -29.67 | 31.8 | 0.23 | -42.5 | 137406 |
| APTUSDT | 6227 | -30.90 | 27.0 | 0.21 | -53.6 | 192457 |
| ATOMUSDT | 4327 | -29.17 | 31.4 | 0.21 | -43.8 | 126303 |
| AVAXUSDT | 4704 | -30.46 | 29.7 | 0.23 | -43.2 | 143333 |
| BCHUSDT | 3065 | -29.90 | 31.0 | 0.25 | -30.9 | 91647 |
| BTCUSDT | 1775 | -28.33 | 32.3 | 0.23 | -27.5 | 50287 |
| DOGEUSDT | 4072 | -28.43 | 32.8 | 0.26 | -35.4 | 115782 |
| DOTUSDT | 5450 | -31.00 | 27.1 | 0.21 | -49.2 | 168961 |
| ETHUSDT | 2721 | -28.48 | 32.2 | 0.27 | -28.4 | 77492 |
| LINKUSDT | 4841 | -32.32 | 26.8 | 0.20 | -48.7 | 156484 |
| LTCUSDT | 2900 | -30.77 | 30.2 | 0.21 | -36.7 | 89228 |
| NEARUSDT | 6475 | -29.11 | 30.8 | 0.25 | -47.6 | 188510 |
| SOLUSDT | 3897 | -28.47 | 31.7 | 0.26 | -35.9 | 110932 |
| TRXUSDT | 150 | -38.28 | 24.7 | 0.15 | -8.5 | 5748 |
| UNIUSDT | 6180 | -28.16 | 32.7 | 0.28 | -42.1 | 174059 |
| XLMUSDT | 4082 | -28.63 | 32.3 | 0.23 | -40.0 | 116859 |
| XRPUSDT | 4059 | -29.44 | 31.5 | 0.25 | -38.1 | 119521 |
| **TOTALE** | **69555** | **-29.69** | **30.4** | **0.24** | n.d. | 192457 |

### 5.3 MomentumBurst A e B

**0 operazioni** su tutte le 17 coppie. Causa tecnica, non di mercato: la strategia guarda
`window_ms = 4000` ms, ma i tick sintetici distano 5.000 ms l'uno dall'altro (60.000/12);
`price_change_pct` trova come riferimento l'ultimo tick stesso e restituisce 0, quindi la
condizione `pct > threshold` non si verifica mai. E' un limite del generatore di tick, non
una prova sulla strategia.

### 5.4 Aggregato complessivo

| Strategia | Trade | E [bps] | Win % | PF | MaxDD [bps] |
|---|---:|---:|---:|---:|---:|
| EMACrossover A | 142.228 | -28,26 | 19,2 | 0,15 | 336.970 |
| EMACrossover B | 69.555 | -29,69 | 30,4 | 0,24 | 192.457 |
| MomentumBurst A/B | 0 | - | - | - | - |

## 6. Lettura dei numeri

- **La perdita e' esattamente il costo.** 24 bps di commissione + 4 bps di slippage = 28 bps.
  L'expectancy misurata e' **-28,26 bps** (A) e **-29,69 bps** (B): il risultato *lordo*
  e' circa zero (-0,3 e -1,7 bps).
- **Il problema non e' il regime**: su 4 mesi di rialzo, ribasso, laterale e stress la
  perdita per operazione e' quasi identica (range -26,8 / -30,9 tra le 17 coppie per A).
- **La strategia e' a media zero**: 211.783 operazioni non mostrano vantaggio statistico.
- **PF 0,15 (A) e 0,24 (B)**, win rate 19% e 30%: coerente con una perdita pari ai costi a
  ogni trade.
- **MaxDD**: e' il massimo per singola coppia; sommando piu' coppie il rischio e' superiore.
- **Costanti**: le stesse conclusioni del test online (300 barre: E -22,9 bps con fee 0,1%,
  qui con fee 0,12% e slippage 2 bps).

## 7. Limiti

1. **Non c'e' la disaggregazione per regime**: i 4 mesi sono concatenati per coppia, quindi
   il report non dice quale mese ha prodotto quale perdita.
2. **Tick sintetici** (12 per barra): non rappresentano il book vero; le strategie di
   microstruttura (MomentumBurst) non sono testate.
3. **Nessun costo di funding/borrow** (spot), nesuna latenza reale, nessuna parzializzazione
   degli ordini.
4. **MaxDD aggregato** = massimo tra coppie, non una curva di equity unica.
5. **17 coppie scelte tra le piu' liquide**: nessuna alt minore.
6. **Parametri non modificati**: e' una fotografia, non un'ottimizzazione. Nessun
   walk-forward e nessuna correzione per i test multipli (Sharpe deflazionato).

## 8. Riproducibilita'

```
cd C:\Users\matti\projects\cryptotraderjules
C:\Users\matti\AppData\Local\Programs\Python\Python311\python.exe scripts/eval_story.py --workers 10
# una coppia / prova veloce:
python scripts/eval_story.py --symbols BTCUSDT --workers 1 --fresh
python scripts/eval_story.py --symbols BTCUSDT --months 2026-11 --max-bars 2000 --fresh
```
Output: `reports/eval_story_results.json`.

## 9. Conclusione

Le strategie **non sono redditizie**: il segnale e' a media zero, e i costi (28 bps per
operazione) generano la perdita. Con questo storico il bot non supererebbe il filtro di
ammissione, indipendentemente dal regime di mercato.

Prossimi passi possibili:
- separare i risultati per regime (una run per mese, 4 run) per vedere se **un** regime
  produca profitto lordo;
- ridurre il turnover (soglia di ingresso piu' alta) e misurare l'effetto su E lorda;
- testare le strategie con dati tick veri (o finestra finestra adattata), perche'
  MomentumBurst non e' stata realmente valutata.
