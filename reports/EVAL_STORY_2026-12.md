# Backtest storico — eval_story

**Progetto:** CryptoTraderJules (`C:\\Users\\matti\\projects\\cryptotraderjules`)
**Data:** 17 dicembre 2026
**Aggiornato:** 19 dicembre 2026 — aggiunta la sezione 23 (tabella di riepilogo del test giornaliero a 20 slot: train +979%, test +9,5%; e il difetto righe = segnali, con i conteggi degli incroci EMA 8/21: 390 in test), e prima la sezione 22 (strategia **giornaliera** su 19 indici e commodity, macro FRED point-in-time; validation AUC 0,515, +42,4 bps per segnale su 433 segnali), e prima la sezione 21 (separazione delle leve: passo 72 ore con i parametri della sezione 19 — validazione AUC 0,447, filtro peggiora), la sezione 20 (regolarizzazione forte e passo 72 ore) e la sezione 18 (filtro Random Forest sul bias di escursione, 36 colonne senza regime: addestramento, validazione, portafoglio e sweep della soglia), e prima la sezione 17 (filtro Random Forest a modello unico sulla crescita della volatilita'), e prima la sezione 16 (filtro Random Forest "tabella proposta", quattro modelli per regime, feature multi-orizzonte lette dal DB), la sezione 15 (candele 1m del motore scritte anche su MySQL in parallelo a Redis), la sezione 14 (repository dal DB) e prima la sezione 12 (filtro Random Forest a modello unico, 28 caratteristiche su 4 mesi insieme) e, prima, la sezione 11 (filtro per regime, con il conto dei trade bloccati) e la sezione 10 (Punto 1: turnover, portafoglio, verifica fuori campione)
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

1. **Regime**: risolto nella sezione 10 (disaggregazione per mese e per regime, mesia separati).
   Il report di questa sezione concatena invece i 4 mesi per coppia.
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

## 10. Aggiornamento — Punto 1: turnover, portafoglio e verifica fuori campione

### 10.1 Obiettivo

Dalla sezione 6: la perdita e' pari ai costi (~28 bps per operazione) e il segnale lordo
e' circa zero. Domanda del Punto 1: **esiste una configurazione con meno operazioni in cui
il segnale lordo supera i costi?** Testata solo **EMACrossover B** (EMA 5/13) con due leve:

- **soglia di separazione**: si apre solo se la distanza tra EMA veloce e lenta, in bps,
  supera una soglia (5, 15, 30, ... bps);
- **timeframe**: 1m (test online), 15m, 60m.

Costi in tutti i test di questa sezione: fee **0,10% per lato** (taker spot OKX Europe) +
slippage 2 bps per lato = **24 bps per operazione** (prima 28 bps, Crypto.com).

Script nuovi, affiancati a `eval_story.py`: `eval_p1.py` (EMA su tick sintetici),
`eval_p1_candles.py` (EMA su close di candele aggregate), `regime_breakdown.py`,
`portfolio_sim.py`, `monthly_portfolio_breakdown.py`. Uscite in `reports/`.

### 10.2 Timeframe e soglia — 4 mesi originali, 17 coppie

EMA calcolate **tick per tick** (stesso generatore a 12 tick per barra):

| Timeframe | Soglia [bps] | Trade | E [bps] | Win % |
|---|---:|---:|---:|---:|
| 15m (tick) | 5 | 15.414 | -35,80 | 28,2 |
| 15m (tick) | 15 | 7.258 | -31,64 | 31,9 |
| 15m (tick) | 30 | 2.326 | -27,66 | 33,2 |

EMA calcolate **sul close delle candele** (una valutazione per candela chiusa, come in live):

| Timeframe | Soglia [bps] | Trade | E [bps] | Win % | PF |
|---|---:|---:|---:|---:|---:|
| 15m (candele) | 5 | 3.232 | -23,06 | 34,2 | 0,70 |
| 15m (candele) | 15 | 594 | -1,16 | 39,4 | 11,64 |
| 15m (candele) | 30 | 79 | **+36,52** | 45,6 | 1,67 |
| 60m (candele) | 5 | 1.333 | -13,93 | 37,3 | 0,89 |
| 60m (candele) | 15 | 491 | -29,72 | 33,6 | 23,74 |
| 60m (candele) | 30 | 109 | **+28,88** | 41,3 | 1,36 |

Solo alzando la soglia (meno trade) la perdita si annulla: candidate 15m sep30 e 60m sep30.

### 10.3 Controprove di stabilita'

**Due meta' del periodo** (`--halves`):

| Config | Meta' | Trade | E [bps] | Win % |
|---|---|---:|---:|---:|
| 15m sep30 | H1 | 47 | +111,79 | 57,4 |
| 15m sep30 | H2 | 32 | -74,04 | 28,1 |
| 60m sep30 | H1 | 57 | +23,66 | 38,6 |
| 60m sep30 | H2 | 52 | +30,54 | 44,2 |

Il 15m si ribalta da H1 a H2 (instabile); il **60m resta positivo in entrambe**.

**Sensibilita' della soglia a 60m**:

| Soglia [bps] | Trade | E [bps] | Win % |
|---:|---:|---:|---:|
| 10 | 811 | -22,21 | 35,5 |
| 20 | 302 | -8,21 | 36,4 |
| 25 | 172 | +13,48 | 39,0 |
| 30 | 109 | +28,88 | 41,3 |
| 35 | 78 | +45,31 | 43,6 |
| 40 | 49 | +77,51 | 46,9 |
| 50 | 25 | +148,02 | 56,0 |
| 60 | 8 | -67,70 | 37,5 |

Crescita monotona fino a 50 bps e poi crollo con 8 trade: tipico effetto "pochi trade,
grande varianza". Configurazione scelta: **B-60m = EMA 5/13 su close 60m, soglia 30 bps**,
SL 1,8 ATR, TP 3,5 ATR, EOD.

### 10.4 Correzione: 2 trade fittizi nel run concatenato

Il run con i 4 mesi in un'unica serie dava **109 trade, E +28,88, somma +31,5%**; rifacendo
il test **un mese per volta** (EMA che riparte da zero) si ottengono **107 trade,
E +18,86, somma +20,2%**. I 2 trade in piu' nascono dal salto di prezzo tra mesi non
consecutivi (2025-09 -> 2026-02): con le EMA "trascinate" dal mese prima il salto crea
segnali fittizi. **Tutti i numeri seguenti usano i mesi separati.**

### 10.5 Per mese e per regime (B-60m, 4 mesi originali)

| Mese | Dir | Vol | Eff | Trade | E [bps] | Win % |
|---|---|---|---:|---:|---:|---:|
| 2025-09 | rialzo | bassa | rumoroso | 15 | +22,29 | 40,0 |
| 2026-02 | ribasso | alta | rumoroso | 39 | +2,95 | 35,9 |
| 2026-08 | rialzo | bassa | efficiente | 25 | +33,71 | 44,0 |
| 2026-11 | ribasso | alta | efficiente | 28 | +25,91 | 46,4 |

Regime letto su BTC/USDT 60m: direzione = rendimento mensile (>= +5% rialzo, <= -5%
ribasso), efficienza = |rendimento| / somma dei movimenti (>= 0,10 efficiente),
volatilita' = dev. std dei rendimenti orari (soglia = mediana dei 4 mesi, 0,50%).

| Raggruppamento | Trade | E [bps] | Win % |
|---|---:|---:|---:|
| rialzo | 40 | +29,4 | 42,5 |
| ribasso | 67 | +12,5 | 40,3 |
| efficiente | 53 | +29,6 | 45,3 |
| rumoroso | 54 | +8,3 | 37,0 |

Positivo in tutti i 4 mesi e in tutti i regimi, ma con 15-39 trade al mese il campione
e' minuscolo.

### 10.6 Portafoglio: 100 EUR unici, sovrapposizione dei segnali

`portfolio_sim.py` ordina i trade per orario, tiene conto delle posizioni ancora aperte e
salta il segnale se sono gia' aperte `max_open` posizioni; ogni posizione vale
`equity / max_open`, con un unico capitale di 100 EUR. Senza limite le posizioni
simultanee arrivano a **7 (media 1,85)**.

| Max posizioni | Eseguiti | Saltati | Equity fine | Ritorno % | MaxDD % |
|---:|---:|---:|---:|---:|---:|
| 1 | 48 | 59 | 119,28 | +19,28 | 19,24 |
| 2 (config bot) | 73 | 34 | 105,56 | +5,56 | 14,08 |
| 3 | 87 | 20 | 108,51 | +8,51 | 9,92 |
| 5 | 102 | 5 | 104,47 | +4,47 | 7,63 |
| 17 (nessun limite) | 107 | 0 | 101,14 | +1,14 | 2,59 |

Il limite 1 vince perche' prende i primi 48 segnali in ordine di tempo (selezione
arbitraria, DD 19%). Con il limite 2 del bot: **+5,6% in 4 mesi**, lordo.

Capitale diviso per 20 (5 EUR a posizione, limite 20), mese per mese:

| Mese | Equity fine | Ritorno % | MaxDD % |
|---|---:|---:|---:|
| 2025-09 | 100,17 | +0,17 | 0,3 |
| 2026-02 | 100,03 | +0,03 | 1,9 |
| 2026-08 | 100,42 | +0,42 | 1,1 |
| 2026-11 | 100,36 | +0,36 | 0,7 |

Con 20 slot ogni trade pesa 1/20 del capitale: **+0,98% in 4 mesi**.

### 10.7 Verifica fuori campione — 4 mesi con gli stessi regimi

**Selezione**: screening di 95 mesi di candele 1h di BTC/USDT (Binance Vision, 2019-01 ->
2026-11, esclusi i 4 mesi originali e il mese in corso) con le stesse soglie (direzione 5%,
efficienza 0,10, volatilita' 0,50%); per ciascuno dei 4 profili si prende il mese piu'
vicino per rendimento, efficienza e volatilita' (distanza normalizzata):

| Profilo | Originale | Nuovo (scelto) | Rend. | Eff | Vol |
|---|---|---|---:|---:|---:|
| rialzo, vol bassa, rumoroso | 2025-09 | **2025-07** | +7,8% | 0,042 | 0,331 |
| ribasso, vol alta, rumoroso | 2026-02 | **2024-04** | -14,7% | 0,054 | 0,630 |
| rialzo, vol bassa, efficiente | 2026-08 | **2023-10** | +28,3% | 0,128 | 0,444 |
| ribasso, vol alta, efficiente | 2026-11 | **2022-06** | -37,6% | 0,110 | 0,989 |

Dati scaricati: **67 file 1m** (4 mesi x 17 coppie; 2022-06 senza APT, non ancora quotata:
16 coppie). 2022-06 e' l'unico candidato del suo profilo ed e' il mese del crollo
Terra/Luna: piu' estremo dell'originale.

**Risultato** (stesso test, mesi separati, 100 EUR per mese, limite 20):

| Mese | Trade | E [bps] | Win % | Equity fine | Ritorno % | MaxDD % |
|---|---:|---:|---:|---:|---:|---:|
| 2025-07 | 40 | -58,68 | 32,5 | 98,82 | -1,18 | 1,5 |
| 2024-04 | 58 | +98,16 | 50,0 | 102,86 | +2,86 | 1,4 |
| 2023-10 | 36 | -82,12 | 33,3 | 98,52 | -1,48 | 1,9 |
| 2022-06 | 79 | -31,56 | 34,2 | 98,73 | -1,27 | 2,3 |
| **Totale (mesi concatenati)** | **213** | **-9,87** | **38,0** | **98,88** | **-1,12** | **3,79** |

| Regime | Trade | E [bps] | Win % |
|---|---:|---:|---:|
| rialzo | 76 | -69,79 | 32,9 |
| ribasso | 137 | +23,36 | 40,9 |
| efficiente | 115 | -47,39 | 33,9 |
| rumoroso | 98 | +34,15 | 42,9 |

Con gli altri limiti: max 1 -> +19,54% (DD 27,3) · max 2 -> -5,53% · max 3 -> -6,40% ·
max 5 -> -4,79% · max 20 -> -1,12%.

**Verdetto**: tre mesi su quattro in perdita, totale **-1,12% lordo** contro +0,98% dei
mesi originali; con il limite 2 del bot **-5,53%** contro +5,56%. **L'edge non si conferma
fuori campione**: stessa tipologia di mercato, risultato che si inverte. I 107 trade
originali erano rumore: troppo pochi per distinguere 20 bps di vantaggio da zero.

### 10.8 Conclusione aggiornata

- EMACrossover B a 1m perde quanto i costi (sezione 5.2). Alzando soglia a 30 bps e
  timeframe a 60m la expectancy passa a +18,9 bps per trade sui 4 mesi, ma **non tiene**
  sui 4 mesi con gli stessi regimi: -9,9 bps.
- **Non c'e' un vantaggio dimostrato**: 320 trade in totale (107 originali + 213 fuori
  campione) e un risultato che dipende dalla soglia (sep50 +148 bps con 25 trade).
- Il bot resta sulla configurazione originale; non va in live con questa strategia.

Prossimi passi:
- test su tutti i 95 mesi, un mese per volta, per misurare la distribuzione della E;
- walk-forward: scegliere la soglia su un periodo e verificarla sul successivo;
- allargare il campione di coppie.

### 10.9 Riproducibilita' (sezione 10)

```
cd C:\Users\matti\projects\cryptotraderjules
# un mese, B-60m sep30 (scrittura reports/eval_p1_month_<MESE>.json)
python scripts/eval_p1_candles.py --months 2025-09 --tf 60 --sep 30 --workers 17 --out reports/eval_p1_month_2025-09.json
# regime e risultato per mese
python scripts/regime_breakdown.py --months 2025-09,2026-02,2026-08,2026-11 --out reports/regime_breakdown_60m_sep30.json
# portafoglio (limiti a confronto) e ripartizione mensile
python scripts/portfolio_sim.py --months 2025-09,2026-02,2026-08,2026-11 --tf 60 --sep 30 --capital 100 --limit 1,2,3,5,20 --out reports/portfolio_sim.json
python scripts/monthly_portfolio_breakdown.py --months 2025-09,2026-02,2026-08,2026-11 --max-open 20 --out reports/monthly_portfolio_breakdown.json
```

Dati di questa sezione: i 67 zip in `data/market/1m/<COPPIA>/` (mesi 2025-07, 2024-04,
2023-10, 2022-06) sono esclusi da Git come il resto di `data/market/`.

## 11. Filtro Random Forest per regime di mercato

### 11.1 Obiettivo

Provare un **filtro sul segnale di acquisto**: quattro `RandomForestClassifier`, uno per
regime di mercato, addestrati ciascuno su **un solo mese del primo set** (17 coppie, candele
60m).  Il modello impara dalle medie (corta 5, lunga 13) e dalla tendenza e predice la
**direzione del prezzo nell'ora successiva**: se il segnale B-60m dice BUY ma il modello del
regime dice «prossima ora in ribasso», l'acquisto viene evitato.  I SELL non si filtrano.

Il **secondo set** (i 4 mesi di validazione di §10.7) e' tenuto **fuori da ogni contatto con
l'addestramento**: il risolutore dei mesi di training rifiuta i mesi di validazione, il dataset
di addestramento non ha un parametro per passargli un mese, e il test di validazione esegue
**sola inferenza** con gli stessi quattro modelli.

### 11.2 Metodologia

* **Dati**: primo set = 2025-09 (laterale calmo), 2026-02 (alta volatilita'), 2026-08 (rialzo
  pulito), 2026-11 (ribasso violento); secondo set = 2025-07, 2024-04, 2023-10, 2022-06.
  Candele 1m dai 135 zip di `data/market/1m/`, aggregate a 60m (close = ultimo close 1m del bucket).
* **Feature** (6, sul close dell'ora chiusa, EMA 5/13): distanza del prezzo dalla EMA corta e
  dalla lunga in bps, separazione con segno fra le due, `trend` (1 se EMA corta > lunga),
  pendenza di ciascuna EMA in bps.  Nessun dato futuro: la feature della barra t usa i close 0..t.
* **Etichetta**: 1 se il close dell'ora successiva e' maggiore di quello della barra t
  (rialzo), 0 se minore o uguale.
* **Modello**: `RandomForestClassifier` (300 alberi, profondita' 6, `min_samples_leaf` 100,
  `max_features` sqrt, `random_state` 42).  Un modello per regime, ~12.000 righe ciascuno.
* **Tenuta interna** (non e' la validazione): per ogni coppia si addestra sul primo 70% delle
  ore del mese e si prova sull'ultimo 30%.
* **Regola del filtro**: il BUY si scarta se P(rialzo prossima ora) < 0,5 (classe prevista =
  ribasso); con meno di 13 ore di storia il filtro si astiene e il segnale passa.
* **Test**: strategia B-60m sep30 (EMA 5/13 su close 60m), SL 1,8 ATR, TP 3,5 ATR, EOD, fee
  0,10%/lato + 2 bps di slippage, 17 coppie, mesi separati (`eval_p1_candles` risponde agli stessi
  numeri di base: 107 trade e 213 trade).  Le feature del filtro nel backtest usano il **close
  vero** della candela oraria (`bar_closes`), non l'ultimo tick sintetico.
* **Soglia**: 0,5 unico, nessuna taratura.

### 11.3 I quattro modelli

| Regime | Mese (primo set) | Righe | Coppie | Quota rialzo | Tenuta interna acc. | AUC |
|---|---|---:|---:|---:|---:|---:|
| laterale_calmo | 2025-09 | 12.002 | 17 | 48,6% | 49,9% | 0,516 |
| alta_volatilita | 2026-02 | 11.186 | 17 | 46,9% | 52,3% | 0,496 |
| rialzo_pulito | 2026-08 | 12.410 | 17 | 48,8% | 50,7% | 0,517 |
| ribasso_violento | 2026-11 | 12.002 | 17 | 45,2% | 53,1% | 0,541 |

Sul mese di addestramento (in campione) l'accuratezza su tutte le ore e' 52,8-55,8% (AUC
0,53-0,59); sui mesi di validazione (sola inferenza) 50,6-52,6% con AUC 0,502-0,537.  Le
probabilita' restano in una banda stretta (0,44-0,54): il modello distingue poco.

### 11.4 Primo test — primo set, con addestramento

| Mese | Regime | Base trade | Base E [bps] | Base Win % | Base somma [bps] | Filtro trade | Filtro E [bps] | Filtro Win % | Filtro somma [bps] | BUY vetati |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025-09 | laterale_calmo | 15 | +22,29 | 40,0 | +334,3 | 7 | -168,66 | 14,3 | -1.180,6 | 11/15 |
| 2026-02 | alta_volatilita | 39 | +2,95 | 35,9 | +114,9 | 11 | +40,16 | 36,4 | +441,8 | 29/35 |
| 2026-08 | rialzo_pulito | 25 | +33,70 | 44,0 | +842,6 | 8 | +113,41 | 50,0 | +907,3 | 20/20 |
| 2026-11 | ribasso_violento | 28 | +25,91 | 46,4 | +725,4 | 25 | +54,76 | 52,0 | +1.369,1 | 3/25 |
| **Totale** | | **107** | **+18,85** | **41,1** | **+2.017,2** | **51** | **+30,15** | **43,1** | **+1.537,6** | **63/95** |

63 BUY scartati su 95 (piu' 4 astensioni per storia corta).  L'expectancy sale di 11,3 bps ma
i trade si dimezzano: la somma cala da +20,2% a +15,4%.  Tre mesi su quattro migliorano in
expectancy, `2025-09` peggiora (7 trade, -168,66 bps).

### 11.5 Secondo test — secondo set, SOLA INFERENZA

| Mese | Regime | Base trade | Base E [bps] | Base Win % | Base somma [bps] | Filtro trade | Filtro E [bps] | Filtro Win % | Filtro somma [bps] | BUY vetati |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022-06 | ribasso_violento | 79 | -31,56 | 34,2 | -2.493,5 | 70 | -35,99 | 34,3 | -2.519,2 | 11/75 |
| 2023-10 | rialzo_pulito | 36 | -82,12 | 33,3 | -2.956,3 | 14 | -224,47 | 14,3 | -3.142,6 | 21/22 |
| 2024-04 | alta_volatilita | 58 | +98,17 | 50,0 | +5.693,6 | 28 | +90,51 | 42,9 | +2.534,3 | 35/55 |
| 2025-07 | laterale_calmo | 40 | -58,68 | 32,5 | -2.347,2 | 21 | -229,69 | 9,5 | -4.823,5 | 20/21 |
| **Totale** | | **213** | **-9,88** | **38,0** | **-2.103,4** | **133** | **-59,78** | **30,1** | **-7.951,0** | **87/173** |

I numeri di base sono gli stessi di §10.7 (213 trade, E -9,87).  Con il filtro: E **-59,78 bps**
e somma **-7.951 bps** contro -2.103 bps; i mesi che erano positivi perdono di piu' (`2024-04`
+5.693 -> +2.534 bps) e i mesi negativi peggiorano (`2025-07` -2.347 -> -4.823 bps).  Il filtro
scarta 87 BUY su 173 e sbaglia: i BUY scartati erano in prevalenza vincenti.

### 11.6 Lettura dei numeri

- **In campione** il filtro sembra migliorare (E +18,85 -> +30,15 bps), ma e' lo stesso mese su
  cui il modello ha imparato: 63 BUY su 95 non superano la prova, e il taglio dei trade dimezza
  comunque il risultato complessivo.
- **Fuori campione** il filtro **peggiora tutto**: E -9,88 -> -59,78 bps, somma -2.103 ->
  -7.951 bps.  L'accuratezza del modello sulle ore del secondo set e' ~51% con AUC ~0,52:
  nessun vantaggio stabile, e sui punti dove il BUY scatta il «ribasso» previsto e' sbagliato
  piu' spesso che giusto.
- **Conto dei trade bloccati** (differenza fra base e filtro, stessi trade meno quelli scartati):

  | Split | Trade bloccati | Di cui vincenti | Win % bloccati | E bloccati [bps] | Somma bloccata [bps] |
  |---|---:|---:|---:|---:|---:|
  | Primo set (in campione) | 56 | 22 | 39,3% | +8,6 | +479,6 |
  | Secondo set (validazione) | 80 | 41 | 51,2% | +73,1 | +5.847,6 |

  In campione il filtro toglie trade **sotto la media** (+8,6 contro +18,85 bps di base): e' il
  meccanismo che fa salire l'expectancy da 18,85 a 30,15 bps, non una scelta di perdenti.
  Fuori campione la selezione si ribalta: i bloccati sono **migliori** della base (51,2% di
  vincenti contro 38,0%), e la loro somma (+5.848 bps) e' esattamente il peggioramento del
  totale (-2.103,4 -> -7.951,0 bps).  Il filtro, insomma, non taglia il rumore: taglia i
  guadagni.
- Il filtro **non e' confermato**: resta nel codice (`signal_engine/ml_filter/`, disattivato in
  `config.yaml`: `ml_filter.enabled: false`) e non va acceso sul bot.

### 11.7 Riproducibilita' (sezione 11)

```
cd C:\Users\matti\projects\cryptotraderjules
# addestramento dei 4 modelli (solo primo set) -> signal_engine/ml_filter/models/*.joblib|json
python scripts/train_rf_filter.py
# primo test (primo set, con addestramento)
python scripts/eval_rf_filter.py --split train --workers 16 --out reports/eval_rf_filter.json --fresh
# test di validazione (secondo set, sola inferenza; senza --fresh conserva il primo)
python scripts/eval_rf_filter.py --split validation --workers 16 --out reports/eval_rf_filter.json
# test del modulo (14 prove)
python -m pytest tests/test_ml_filter.py -q
```

Uscite: `reports/rf_filter_training.json` (modelli e tenuta interna), `reports/eval_rf_filter.json`
(per coppia, mese e split), modelli in `signal_engine/ml_filter/models/`.  Tempo: addestramento
36 s, primo test ~92 s, validazione ~103 s con 16 processi.

## 12. Filtro Random Forest a modello unico

### 12.1 Obiettivo

La sezione 11 lasciava aperto un dubbio: il filtro per regime e' fallito perche' aveva
**6 caratteristiche** e **un solo mese** per modello (12.000 righe), o perche' la direzione
dell'ora successiva non e' prevedibile?  Qui si riprova con un **modello solo** addestrato
su tutti e quattro i mesi insieme (46.852 righe) e su **28 caratteristiche**.  Se il
dubbio era la poverta' del modello, il filtro deve migliorare; se resta a caso, il filo
del filtro si chiude.

### 12.2 Metodologia

* **Dati**: primo set (i 4 mesi di addestramento, §11.2) per addestrare e per il primo
  test; secondo set (2022-06, 2023-10, 2024-04, 2025-07) per la sola inferenza.
* **Righe**: 46.852 (17 coppie x 4 mesi, 11.815 laterale_calmo, 10.999 alta_volatilita',
  12.223 rialzo_pulito, 11.815 ribasso_violento), quota rialzo 47,5%.
* **Caratteristiche** (28, tutte dal passato fino alla barra chiusa t):
  `ema_fast_bps`, `ema_slow_bps`, `sep_bps`, `trend`, pendenza delle due EMA;
  rendimento 1h, 3h, 24h in bps; volatilita' 24h; escursione 1h; corpo e ombre della
  candela; posizione del close nella candela (`close_pos`); rapporto e z della 24
  (`volume_ratio_24`, `volume_z24`); RSI 14; ATR 14 in bps; posizione nel range 24h;
  ora e giorno della settimana in seno/coseno; 4 colonne di regime (una calda).
* **Modello**: `RandomForestClassifier` 300 alberi, profondita' 6, `min_samples_leaf` 100,
  `max_features` sqrt, `random_state` 42 (stessi iperparametri della §11).
* **Etichetta**: 1 se il close dell'ora successiva e' maggiore di quello della barra t,
  0 altrimenti (identica alla §11).
* **Tenuta interna**: per coppia si addestra sul primo 70% delle ore e si prova sull'ultimo
  30% (14.093 righe).
* **Regola del filtro**: BUY scartato se P(rialzo) < 0,5; con meno di 13 ore di storia il
  filtro si astiene.  Soglia 0,5 unica, nessuna taratura.
* **Test**: strategia B-60m sep30 (EMA 5/13 sul close 60m), SL 1,8 ATR, TP 3,5 ATR, EOD,
  fee 0,10%/lato + 2 bps di slippage, 17 coppie, mesi separati (stessi numeri di base
  della §11: 107 e 213 trade).

### 12.3 Il modello

| Prova | Righe | Quota rialzo | Accuratezza | Bilanciata | AUC | Quota «rialzo» predetta |
|---|---:|---:|---:|---:|---:|---:|
| Tenuta interna (30% delle ore) | 14.093 | 47,1% | 51,7% | 50,4% | 0,508 | — |
| In campione (tutte le ore) | 46.852 | 47,5% | 57,6% | 55,8% | 0,621 | 15,3% |
| Validazione (tutte le ore, 4 mesi) | 47.381 | 49,2% | 51,4% | 50,9% | 0,522 | 15,6% |

Dentro i mesi di addestramento il modello arriva a 57,6% di accuratezza (AUC 0,621); appena
le ore sono nuove si schianta a **51,4% con AUC 0,522**, e gia' sulla tenuta interna dello
stesso periodo vale 51,7% (AUC 0,508).  Il modello predice «rialzo» solo per il **15%** delle
ore: le probabilita' stanno quasi sempre sotto 0,5, quindi con soglia 0,5 il filtro veta
quasi tutti i BUY.  Le importanze sono piatte (0,03-0,05 l'una, le due colonne di ora le
piu' alte): il modello non ha trovato nessuna caratteristica dominante.

### 12.4 Primo test — primo set, con addestramento

| Mese | Regime | Base trade | Base E [bps] | Base Win % | Base somma [bps] | Filtro trade | Filtro E [bps] | Filtro Win % | Filtro somma [bps] | BUY vetati |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2025-09 | laterale_calmo | 15 | +22,29 | 40,0 | +334,3 | 8 | -87,24 | 25,0 | -697,9 | 10/15 |
| 2026-02 | alta_volatilita | 39 | +2,95 | 35,9 | +114,9 | 21 | -132,81 | 19,0 | -2.789,1 | 20/34 |
| 2026-08 | rialzo_pulito | 25 | +33,70 | 44,0 | +842,6 | 11 | +150,02 | 54,5 | +1.650,2 | 17/20 |
| 2026-11 | ribasso_violento | 28 | +25,91 | 46,4 | +725,4 | 13 | +30,89 | 53,8 | +401,6 | 20/27 |
| **Totale** | | **107** | **+18,85** | **41,1** | **+2.017,2** | **53** | **-27,08** | **35,8** | **-1.435,2** | **67/96** |

67 BUY scartati su 96 (4 astensioni).  Anche **in campione** il filtro peggiora: E da
+18,85 a **-27,08 bps**, somma da +2.017 a **-1.435 bps**.  Due mesi migliorano (2026-08,
2026-11), due rovinano (2025-09, 2026-02).

### 12.5 Secondo test — secondo set, SOLA INFERENZA

| Mese | Regime | Base trade | Base E [bps] | Base Win % | Base somma [bps] | Filtro trade | Filtro E [bps] | Filtro Win % | Filtro somma [bps] | BUY vetati |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2022-06 | ribasso_violento | 79 | -31,56 | 34,2 | -2.493,5 | 45 | -92,83 | 26,7 | -4.177,2 | 47/80 |
| 2023-10 | rialzo_pulito | 36 | -82,12 | 33,3 | -2.956,3 | 21 | -187,71 | 19,0 | -3.941,9 | 15/22 |
| 2024-04 | alta_volatilita | 58 | +98,17 | 50,0 | +5.693,6 | 29 | +73,41 | 41,4 | +2.128,8 | 43/54 |
| 2025-07 | laterale_calmo | 40 | -58,68 | 32,5 | -2.347,2 | 26 | -134,62 | 23,1 | -3.500,2 | 14/21 |
| **Totale** | | **213** | **-9,88** | **38,0** | **-2.103,4** | **121** | **-78,43** | **28,1** | **-9.490,5** | **119/177** |

E **-78,43 bps** contro -9,88 bps di base, somma **-9.490 bps** contro -2.103 bps.  Anche
l'unico mese positivo (2024-04) dimezza il risultato col filtro.  Il filtro veta 119 BUY
su 177.

### 12.6 Lettura dei numeri

- **Non e' un problema di dati o di caratteristiche.**  Dal regime (6 caratteristiche, 1
  mese per modello) al modello unico (28 caratteristiche, 4 mesi, 46.852 righe) il verdetto
  non cambia: fuori campione l'AUC resta ~0,52 e il filtro peggiora.  La previsione della
  direzione dell'ora successiva e' ~50/50 con queste informazioni.
- **In campione peggiora anche lui**, a differenza del filtro per regime che in campione
  migliorava: e' la prova che il «miglioramento» della §11.4 era il modo in cui il modello
  tagliava i trade sotto la media su un solo mese, non una capacita' previsionale.
- **Conto dei trade bloccati** (stessi trade meno quelli scartati):

  | Split | Trade bloccati | Di cui vincenti | Win % bloccati | E bloccati [bps] | Somma bloccata [bps] |
  |---|---:|---:|---:|---:|---:|
  | Primo set (in campione) | 54 | 25 | 46,3% | +63,9 | +3.452,4 |
  | Secondo set (validazione) | 92 | 47 | 51,1% | +80,3 | +7.387,1 |

  Fuori campione i bloccati sono **migliori** della base (51,1% di vincenti contro 38,0%,
  +80,3 bps contro -9,88): il filtro taglia i guadagni e lascia le perdite.  La somma
  bloccata (+7.387 bps) e' esattamente il peggioramento del totale (-2.103 -> -9.490 bps).
- **La tenuta interna** (51,7%, AUC 0,508) e' il numero decisivo: dentro gli stessi quattro
  mesi di addestramento, sul 30% delle ore che il modello non ha visto, la previsione non
  batte il caso.  Le probabilita' in una banda stretta (predice «rialzo» nel 15% delle ore)
  rendono la soglia 0,5 un taglio cieco.
- **Filo chiuso**: il filtro Random Forest, sia a regime sia unico, non e' confermato.
  `ml_filter.enabled: false` resta in `config.yaml`; i modelli restano nel codice
  (`signal_engine/ml_filter/`, file `*_single.py` e `models/single.*`) come documento
  dell'esperimento e non vanno accesi sul bot.
- **La domanda da qui in avanti** non e' piu' «quale filtro»: la base B-60m gia' perde
  fuori campione (§10.7, E -9,88 bps su 213 trade), quindi il filtro lavora su un segnale
  senza vantaggio.  Oppure si allarga il campione per il test di potenza (quanti trade
  servono per distinguere +18,85 bps da zero), oppure si cambia orizzonte di previsione.

### 12.7 Riproducibilita' (sezione 12)

```
cd C:\Users\matti\projects\cryptotraderjules
# addestramento del modello unico (solo primo set) -> signal_engine/ml_filter/models/single.joblib|json
python scripts/train_rf_single.py
# primo test (primo set, con addestramento)
python scripts/eval_rf_single.py --split train --workers 16 --out reports/eval_rf_single.json --fresh
# test di validazione (secondo set, sola inferenza; senza --fresh conserva il primo)
python scripts/eval_rf_single.py --split validation --workers 16 --out reports/eval_rf_single.json
```

Uscite: `reports/rf_single_training.json` (modello, caratteristiche, tenuta interna),
`reports/rf_single_label_check.json` (accuratezza in campione e in validazione su tutte le
ore), `reports/eval_rf_single.json` (per coppia, mese e split).  Tempo: addestramento ~1
minuto, primo test ~100 s, validazione ~110 s con 16 processi.  Richiede `scikit-learn`
(lo stesso della sezione 11).



## 13. Dati di mercato in MySQL: giornaliere e minuti delle crypto nuove

Il backtest della sezione 12 leggeva gli zip Binance Vision mese per mese, con le
candele 1m sciolte in memoria.  Per aprire gli orizzonti 1g e 3g (caratteristiche
multi-timeframe) i dati sono stati portati nel database `finance_mysql` (schema
`FINANCE`, MySQL 8.4.13 su 127.0.0.1:3399).

### 13.1 Cosa e' stato scritto

| Tabella | Righe | Contenuto |
|---|---:|---|
| `ASSET` | 103 | anagrafica: 103 codici (prima 96); aggiunte APT, ATOM, BCH, LTC, TRX, UNI, XLM come `crypto`, `unita` USDT, `fonte` BINANCE |
| `ASSET_VALORI` | 519.858 | giornaliere: 443.315 investing + 74.886 apifred (macro FRED, spostate dal duplicato `asset_valori` poi rimosso) + 1.657 binance |
| `ASSET_VALORI_MINUTO` | 5.856.480 | minuti 1m Binance: 17 coppie, 8 mesi sparsi (2022-06, 2023-10, 2024-04, 2025-07, 2025-09, 2026-02, 2026-08, 2026-11), PK `(codice, data)`, FK su `ASSET` |

- Le **1.657 giornaliere binance** sono ricavate dai minuti per le 7 crypto nuove:
  apertura = primo minuto, chiusura = ultimo, massimo/minimo sul giorno, volume = somma;
  `valore` = (chiusura/chiusura del giorno prima - 1) * 100, NULL nelle 55 righe di
  confine fra blocchi mensili (il giorno prima non esiste).
- I minuti sono i 135 zip Binance (`data/market/1m/<PAIR>USDT/`), prezzi troncati a 6
  decimali e volumi a 8 (come li scrive il DB).  Ogni giorno ha 1.440 minuti, 0 giorni
  incompleti; 347.040 righe per coppia (241 giorni), APT 303.840 (manca 2022-06).
- Attenzione storica: gli zip 2022-06, 2023-10, 2024-04 hanno `open_time` in
  **millisecondi**, gli altri in **microsecondi**; il caricatore converte in UTC.

### 13.2 Validazione indipendente (sottoagente, sola lettura)

Un sottoagente ha rifatto conteggi, struttura, controllo incrociato con gli zip e con
le giornaliere, senza fidarsi delle dichiarazioni.  Esito: **PASS** su struttura
(PK/FK/indici), conteggi (103 / 519.858 con le tre fonti / 5.856.480), giorni
completi, NULL `valore` = 55, open/close dentro [minimo, massimo] = 0 violazioni,
totali mensili di 3 coppie-mese ricalcolati dagli zip (BTC 2022-06, ATOM 2023-10,
ETH 2026-02) coerenti fino all'ultimo decimale.

Il suo unico «FAIL» (giornaliere sfasate di 1-2 ore) e' **un falso allarme**: aveva
convertito `open_time` nell'ora locale di Roma invece che in UTC.  Controllo rifatto in
UTC: XLM 2022-06-10 zip -> open 0,1399 / close 0,1331 / min 0,1317 / max 0,1411 / vol
78.780.456 = riga `ASSET_VALORI`; APT 2025-07-15 zip -> 4,974 / 5,096 / 4,783 / 5,115 /
6.880.888,44 = riga `ASSET_VALORI`.  I primi record degli zip sono le 00:00 UTC (non le
01:00/02:00: quelle sono le 00:00 UTC lette come ora di Roma).

### 13.3 Cosa serve ancora

La classe di accesso (`signal_engine/market_data.py`, `MarketDataRepository`) e il
passaggio dei lettori dagli zip al DB sono in attesa di approvazione; il piano e' nella
conversazione del 18/12/2026.
## 14. Classe `MarketDataRepository`: dal DB candele, indicatori e caratteristiche

`signal_engine/market_data.py` legge tutto dal data base `finance_mysql` (schema
`FINANCE`), senza file zip ne' rete.  DSN da `FINANCE_DB_DSN` (nel `.env`, non
versionato) o iniettato; `PyMySQL` caricato solo alla prima connessione.

### 14.1 Come e' fatta

- **Asset dinamici**: ogni metodo accetta `simboli=None` (= tutti i codici che
  hanno dati nel periodo richiesto, decisi da una query sul DB) oppure una lista.
- **Un metodo per funzione**, ognuno restituisce `{codice: [righe]}` ordinate,
  mai interpolate, con `ts` in millisecondi UTC:
  `simboli`, `copertura`, `blocchi`, `lacune`, `barre_1m`, `barre`, `giornaliere`,
  `chiusure`, `rsi`, `bollinger`, `stoch_rsi`, `adx`, `atr`, `ema`, `rendimenti`,
  `caratteristiche` (le 28 colonne di `ml_filter.features_single`, riusate).
- **Orizzonti**: `minuti` = 15, 60, 240, ... aggregati in SQL dai minuti 1m
  (bucket completi allineati all'epoca UTC); 1440 = giornaliere da `ASSET_VALORI`;
  4320 = 3 giorni aggregati dalle giornaliere.
- **Niente sguardo in avanti**: periodo semiaperto `[start, end)`; gli indicatori
  scaldano dal principio del blocco contiguo che contiene `start` (se il blocco
  inizia tardi, le prime righe non hanno valore e non compaiono).
- Formule: RSI di Wilder 14; Bollinger 20 / 2 scarti con `bb_pos` e
  `bb_width_pct`; StochRSI 14 / 3 / 3 (`k`, `d`); ADX di Wilder 14 con +DI/-DI/DX;
  ATR di Wilder 14 (+ `atr_pct`); EMA 5 e 13 con semina a media semplice
  (`ema_diff_pct`, `trend`, pendenze); rendimenti `ret_1`, `ret_5` in %.
  Sono gli indicatori della classifica di Sobreiro et al. (2026) per Bitcoin
  multi-orizzonte (posizione BB, RSI, StochRSI %K/%D, ADX, differenza EMA,
  direzione, rendimento 1 periodo, piu' ampiezza BB e rendimento 5 periodi).

### 14.2 Verifiche

```
python -m pytest tests/test_market_data_db.py -q        # 19 prove (pure + DB)
python scripts/verifica_repository_db.py                # 12 controlli indipendenti
```

- `scripts/verifica_repository_db.py` rilegge gli zip con un lettore proprio e
  ricalcola gli indicatori con formule separate (numpy/pandas, semine di Wilder):
  **12/12 PASS**.  Candele 60m: 17 coppie x 2 mesi = 24.480 barre, stessi ts e
  valori (scarto massimo 1,1e-15).  Indicatori BTC 2025-09: stesse righe di
  `attesi` (706 RSI, 701 Bollinger, 689 StochRSI, 706 ATR, 693 ADX, 707 EMA,
  715 rendimenti), 0 righe diverse.  Giornaliere `binance` = aggregato dei minuti.
- `tests/test_market_data_db.py`: prove pure (formule, aggregazioni, blocchi,
  tempo) + integrazione (asset dinamici: 16 coppie a 2022-06 senza APT; periodo
  semiaperto; bucket incompleti esclusi; avvio dal blocco; niente sguardo in
  avanti; `caratteristiche` = `single_feature_rows` sui barre del DB, 696 righe
  uguali a 1e-14; `blocchi` = 8 blocchi, `lacune` coerenti).
- Prova a mano su tutti gli orizzonti: 15m/60m/4h dai minuti, 1440 e 4320 dalle
  giornaliere; 64 codici con giornaliere OHLC nel DB (indici, materie prime,
  crypto) e 17 coppie con i minuti.

### 14.3 Confronto con un sottoagente isolato: 5 periodi, 23 serie, zero differenze

Richiesta di Mattia: 5 periodi diversi calcolati dal DB da un sottoagente
isolato, non contaminato dal codice delle funzioni, poi confronto finale.

- **Sottoagente** (`flash-middle`, delega `deleg_678153c1`): ricevute solo le
  regole del DB e le formule a parole; vietato leggere `signal_engine/*`,
  `tests/*`, `scripts/verifica_*` e i report. Ha scritto un suo script e ha
  prodotto `reports/verifica_5periodi_sottoagente.json`.
- **Casi**: (1) BTC 15m 2023-10-10..12 rsi+bollinger+stoch_rsi; (2) ETH 60m
  2025-09-15..18 adx+atr+ema; (3) SOL 240m 2025-09-10..25 rsi+adx+ema+rendimenti;
  (4) BTC 1440 2025-08-20..09-10 rsi+bollinger+ema+rendimenti; (5) ETH 4320
  2026-01-01..11-30 ema+rsi+atr+rendimenti.
- **Confronto**: `scripts/confronta_verifica_5periodi.py` ricalcola i 5 casi con
  `MarketDataRepository` (`reports/verifica_5periodi_repository.json`) e li mette
  a confronto riga per riga: **PASS 23/23**, scarto massimo **0.00e+00** su
  candele (open/high/low/close/volume) e su ogni colonna di ogni indicatore; i due
  JSON risultano identici anche come struttura.
- **Lezione sulla delega**: il brief era troppo lungo e non vietava verifiche
  extra; il sottoagente ha finito il JSON in ~2 minuti e poi si e' messo a
  rifare un controllo proprio con SQL (lento e fuori scopo). Il brief deve
  chiudere con: "salva il file, non fare altri controlli, rispondi e basta".

## 15. Candele 1m del motore anche su MySQL: scrittura parallela all'uscita su Redis

Obiettivo: quando il motore calcola una candela 1m e la chiude (va su Redis
`signal_engine:1m_candle_history:{SYMBOL}`), la stessa candela finisce in
`FINANCE.ASSET_VALORI_MINUTO` **senza bloccare il motore**.  Chiave primaria
(codice, data): un riavvio o una riscrittura aggiornano la riga, non la duplicano.

### 15.1 Come e' fatto

- `signal_engine/candle_writer.py` — classe `CandleWriter`: coda in memoria,
  `enqueue(candela)` sincrono e mai bloccante (non solleva: una candela rotta non
  ferma il motore), task di sfondo che ogni `MINUTE_DB_FLUSH_INTERVAL_SEC` (1 s)
  svuota la coda in lotti da `MINUTE_DB_FLUSH_MAX_BATCH` (200) con un solo
  `INSERT ... ON DUPLICATE KEY UPDATE` (codice, data, apertura, massimo, minimo,
  chiusura, volume, fonte).  Lo scrittore gira in un thread dedicato (pymysql);
  se il DB non risponde le righe tornano in coda e si ritenta al giro dopo; coda
  piena a 100.000 righe = nuove scartate con errore a log.
- Mappatura: `BTCUSDT -> BTC` (suffisso USDT via); `data` = inizio minuto UTC
  (stessa convenzione della colonna); `fonte='cryptocom_live'`;
  `volume` = somma delle quantita' dei tick; `volume_quote`, `numero_trade`,
  `volume_taker_*` restano NULL (la candela del motore non li ha).  Un symbol il
  cui codice non esiste in `ASSET` viene scartato (la FK non scatta).
- Aggancio: `signal_engine/breakout_1m.py::_close_candle`, subito dopo
  `_persist_history`.  `signal_engine/main.py`: il writer nasce in
  `SignalEngine.__init__`, parte in `run()`, si ferma nel `finally` di `main()`.
- Config: `MINUTE_DB_ENABLED` (default true), `MINUTE_DB_FONTE`,
  `MINUTE_DB_FLUSH_INTERVAL_SEC`, `MINUTE_DB_FLUSH_MAX_BATCH`, `FINANCE_DB_DSN`.
  `MINUTE_DB_ENABLED=false` spegne la scrittura senza toccare il resto.
- Docker: il `FINANCE_DB_DSN` del `.env` punta a `127.0.0.1:3399` (l'host);
  dentro il container serve `finance_mysql:3306`.  Al momento della prova il DB
  era un progetto Docker a se' (rete `db_default`), quindi `signal_engine` montava
  la rete esterna `finance_db`; dal trasferimento di `finance_mysql` in
  `docker-compose.yml` (18/12/2026) i due servizi stanno sulla stessa rete
  `cryptoscalper_net`, il DB e' un servizio della pila (porta 3399, volume esterno
  `db_finance_mysql_data`) e `signal_engine` dipende dal suo healthcheck;
  `FINANCE_DB_DSN: ${FINANCE_DB_DSN_DOCKER:-}` in `environment:` e' invariato.
  `PyMySQL==1.2.4` aggiunto a `signal_engine/requirements.txt`.

### 15.2 Prove

| Prova | Comando | Esito |
| --- | --- | --- |
| unita' (9 casi, esecutore finto, nessun DB) | `pytest tests/test_candle_writer.py -q` | 9 passati |
| integrazione su MySQL reale (minuto di prova 2026-12-01 10:00 UTC, poi cancellato) | `python scripts/verifica_candle_writer_db.py` | PASS 5/5: 2 candele su 3 accodate (ZZZUSDT scartata), OHLCV esatti, data UTC, riscrittura = 1 riga aggiornata, 0 righe di prova rimaste |
| suite intera | `pytest tests -q --ignore=tests/integration` | 72 passati, 1 fallito (`test_reporter_telegram_format`, difetto noto) |
| prova viva: stack acceso con immagine ricostruita, bot avviato via `/api/bot/start` | `docker logs cryptoscalper_signal_engine` | `CandleWriter avviato (ogni 1.0s, max_batch=200, fonte=cryptocom_live)`, nessun errore |
| confronto indipendente Redis -> MySQL (ultimi 5 min) | `python scripts/verifica_live_candle_db.py --minuti 5` | PASS 10/10 simboli: 2 candele ciascuno (11:55 e 11:56 UTC del 18/12), OHLCV identici |

Estratto della prova viva, BTC 18/12/2026 (Redis e MySQL letti separatamente):

| minuto UTC | open | high | low | close | volume |
| --- | --- | --- | --- | --- | --- |
| 11:55 | 44528.46 | 44528.46 | 44523.52 | 44523.52 | 0.02666 |
| 11:56 | 44523.52 | 44538.28 | 44517.70 | 44525.96 | 0.03395 |

### 15.3 Note

- In tabella c'erano gia' 10 righe `fonte='cryptocom_live'` del 16/12/2026 12:27
  (10 simboli, open=high=low=close): non vengono da questa prova e non sono state
  toccate.  Le righe della prova viva sono quelle del 18/12 dalle 11:55.
- Il prezzo minimo scrivibile in `apertura..chiusura` e' 0,000001
  (decimal(15,6)): una moneta piu' economica si azzererebbe.  Le 10 coppie del
  bot sono tutte sopra 0,04.

### 15.4 Riproducibilita'

```bash
# attesa: stack spento o acceso, immagine signal_engine ricostruita
docker compose -f docker-compose.yml -f docker-compose.override.yml up -d --build redis data_ingestion signal_engine api_gateway
curl -s http://127.0.0.1:8011/api/health
PW=$(grep '^ADMIN_PASSWORD=' .env | cut -d= -f2)
TOK=$(curl -s -X POST http://127.0.0.1:8011/api/login -d "username=admin&password=$PW" | python -c "import sys,json;print(json.load(sys.stdin)['access_token'])")
curl -s -X POST http://127.0.0.1:8011/api/bot/start -H "Authorization: Bearer $TOK"
# dopo ~2 minuti
python scripts/verifica_live_candle_db.py --minuti 5
```

## 16. Filtro Random Forest "tabella proposta": quattro modelli, uno per regime

Obiettivo: rifare il filtro Random Forest del segnale BUY **come il primo esperimento**
(quattro modelli, uno per regime di mercato) ma con le variabili che la ricerca
multi-orizzonte mette in cima (Sobreiro et al. 2026) e non piu' quelle dell'ora:
36 colonne — le stesse 9 funzioni (Bande di Bollinger `bb_pos` e `bb_width_pct`,
RSI 14, Stochastic RSI %K e %D, ADX 14, differenza EMA in %, `trend`, ritorno a
1 barra) su quattro orizzonti (1h, 4h, 1d, 3d) — piu' il regime di mercato scelto
a mano (una colonna uno-a-uno per ciascuno dei 4 regimi), per 40 colonne totali.
Tutto letto dal DB `finance_mysql` dalla classe `MarketDataRepository`
(`caratteristiche_proposta`), non dagli zip.

### 16.1 Dati

| Voce | Valore |
| --- | --- |
| Sorgente | `FINANCE.ASSET_VALORI_MINUTO` (17 coppie, 8 mesi) per 1h e 4h; `FINANCE.ASSET_VALORI` per 1d e 3d: fonte `investing` per 10 coppie, fonte `binance` (candele 1d Binance dal listino, scaricate da `scripts/caricare_giornaliere_binance.py`) per le 7 coppie APT ATOM BCH LTC TRX UNI XLM |
| Coppie usate | 17 (ADA APT ATOM AVAX BCH BTC DOGE DOT ETH LINK LTC NEAR SOL TRX UNI XLM XRP); in 2022-06 sono 16 perche' APT e' listata a ottobre 2022 |
| Righe di addestramento | 39.848 (2025-09: 10.064; 2026-02: 9.248; 2026-08: 10.472; 2026-11: 10.064) |
| Righe di validazione | 40.547 (2022-06: 9.488; 2023-10: 10.489; 2024-04: 10.081; 2025-07: 10.489), usate SOLO per l'inferenza |

Le 7 coppie Binance prima avevano giornalieri solo dentro gli 8 mesi (ricavati dai
minuti), senza i 120/400 giorni di avviamento: con quelli il dataset scendeva a 10
coppie e la baseline cambiava perfino di segno. Caricati i giornalieri dal listino
(`caricare_giornaliere_binance.py`, 2.284-3.293 righe per coppia), il dataset torna
a tutte e 17 le coppie: la baseline coincide con quella di §10 (107 trade, E +18,85
in addestramento; 213 trade, E -9,88 in validazione, somma -2.103,4 bps).

Prima di usare le giornaliere come contesto: chiusura investing contro close
dell'ultima ora Binance dello stesso giorno (BTC, 8-12/09/2025) — scarto 0,01-0,03%
su apertura, massimo, minimo e chiusura; il giorno e' lo stesso (UTC).

Allineamento: una riga per candela oraria chiusa; le funzioni a 4h / 1d / 3d
entrano solo se la loro barra e' chiusa entro la fine dell'ora (shift di un
orizzonte intero, stile as-of). Verifica: riga delle 11:00 del 10/09/2025 (chiusa
alle 12:00) -> `bb_pos_4h` = barra 4h delle 08:00, `bb_pos_1d` e `bb_width_pct_1d`
= giorno 09/09, `rsi_14_4h` = stessa barra: valori identici ai metodi pubblici
(`bollinger`, `rsi`). La riga esiste solo se tutti e quattro gli orizzonti hanno
valore: le prime ~5 giorni di ogni mese restano fuori (avviamento StochRSI 4h).

### 16.2 Metodo

- Quattro `RandomForestClassifier`, uno per regime (chiave `proposta_<regime>`),
  addestrati ciascuno sul **solo** mese del proprio regime del primo set
  (`TRAIN_MONTHS`: 2025-09 laterale calmo, 2026-02 alta volatilita', 2026-08
  rialzo pulito, 2026-11 ribasso violento); iperparametri del primo filtro
  (300 alberi, profondita' 6, foglia minima 100, `max_features` sqrt,
  `random_state` 42). Tenuta interna cronologica: primo 70% delle ore di ogni
  coppia per l'addestramento, ultimo 30% per la prova: AUC 0,470 / 0,506 / 0,533 /
  0,497 — il modello non separa le ore nemmeno dentro il proprio mese.
- Backtest identico a `eval_rf_filter` / `eval_rf_single`: EMA 5/13 su close di
  candele 60m variante B sep 30 bps, SL 1.8 ATR, TP 3.5 ATR, chiusura a fine mese,
  fee 0,10% per lato, slippage 2 bps. Il filtro veta il BUY se
  P(rialzo prossima ora) < 0,5; i SELL passano. Baseline e filtrato girano sulle
  stesse 17 coppie.

### 16.3 Addestramento (primo set, in campione)

| Mese | Regime | Base tr | Base E | Base win | Filtro tr | Filtro E | Filtro win | Vetati/BUY | Bloccati | Bloccati E |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025-09 | laterale calmo | 15 | +22,29 | 40,0% | 9 | -100,70 | 22,2% | 17/27 | 6 | +206,77 |
| 2026-02 | alta volatilita' | 39 | +2,95 | 35,9% | 24 | +71,35 | 45,8% | 37/70 | 15 | -106,49 |
| 2026-08 | rialzo pulito | 25 | +33,70 | 44,0% | 11 | +148,71 | 63,6% | 30/36 | 14 | -56,66 |
| 2026-11 | ribasso violento | 28 | +25,91 | 46,4% | 13 | +66,74 | 61,5% | 39/55 | 15 | -9,48 |
| **totale** | | **107** | **+18,85** | **41,1%** | **57** | **+58,06** | **49,1%** | **123/188** | **50** | **-25,84** |

Filtrato: profit factor 1,41 contro 1,12 della base; i 50 trade bloccati rendono
-25,8 bps (sotto la media) — in campione il veto toglie soprattutto perdenti, ma
il mese 2025-09 peggiora (22,29 -> -100,70). 26 BUY su 188 passano senza veto
(riga mancante).

### 16.4 Validazione (secondo set, mai in addestramento)

| Mese | Regime | Base tr | Base E | Base win | Filtro tr | Filtro E | Filtro win | Vetati/BUY | Bloccati | Bloccati E |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-06 | ribasso violento | 79 | -31,56 | 34,2% | 42 | -105,73 | 26,2% | 114/159 | 37 | +52,63 |
| 2023-10 | rialzo pulito | 36 | -82,12 | 33,3% | 21 | -251,17 | 9,5% | 31/47 | 15 | +154,55 |
| 2024-04 | alta volatilita' | 58 | +98,17 | 50,0% | 35 | +113,05 | 51,4% | 60/118 | 23 | +75,52 |
| 2025-07 | laterale calmo | 40 | -58,68 | 32,5% | 21 | -229,69 | 9,5% | 39/41 | 19 | +130,33 |
| **totale** | | **213** | **-9,88** | **38,0%** | **119** | **-88,93** | **27,7%** | **244/365** | **94** | **+90,20** |

Baseline: win 38,0%, PF 0,95, somma -2.103,4 bps. Filtrato: win 27,7%, PF 0,59,
somma -10.582,1 bps. I 94 trade bloccati rendono +90,2 bps con il 51,1% di
vincenti: **il filtro veta soprattutto i vincenti**. Tre mesi su quattro peggiorano
(il solo 2024-04 migliora di poco).

**Rendimento sul capitale** (portafoglio da 100 EUR, allocazione = capitale / limite di
posizioni aperte insieme, come `scripts/portfolio_sim.py`; 4 mesi per set; massima
perdita dal picco fra parentesi):

| Limite posizioni | Addestramento base | Addestramento filtro | Validazione base | Validazione filtro |
| ---: | ---: | ---: | ---: | ---: |
| 1 (un trade alla volta) | +11,42% (-20,8%) | +6,54% (-15,1%) | -4,18% (-30,6%) | **-50,45%** (-51,6%) |
| 2 (meta' capitale per trade) | +2,30% (-14,9%) | +6,48% (-9,6%) | -25,68% (-31,5%) | **-42,21%** (-44,5%) |
| 20 (5% del capitale per trade) | +0,93% (-2,3%) | +1,06% (-1,5%) | -3,73% (-4,7%) | **-7,53%** (-7,7%) |

Con il limite 1 molti trade vengono saltati perche' le posizioni si sovrappongono fra
le coppie (91 presi su 213 in validazione): il confronto va letto a parita' di regole.

### 16.5 Lettura e limiti

- Con le variabili della "tabella proposta" (multi-orizzonte) e il regime a mano
  succede cio' che era successo con le 6 dell'ora (sez. 11): in campione il veto
  sembra migliorare (E +18,85 -> +58,06 bps), fuori campione distrugge l'expectancy
  (-9,88 -> -88,93 bps) e su 100 EUR toglie 50 EUR con un trade alla volta.
- Il modello non ha potere previsionale nemmeno in campione: AUC di tenuta interna
  0,47-0,53 sui quattro regimi; in campione l'expectancy sale perche' il veto scarta
  perdenti dentro il mese che il modello ha gia' visto, non perche' predica l'ora.
- Il filtro lascia passare senza veto i primi ~5 giorni di ogni mese (righe non
  ancora complete) e i BUY senza riga: 26 su 188 in campione, 49 su 365 in
  validazione.
- 1d e 3d vengono dal feed investing (10 coppie) e dalle candele 1d Binance
  (7 coppie): stesso confine di giornata UTC, prezzi combacianti entro 0,03% tra le
  due fonti, volume non usato.
- Verdetto: **non confermato**. Non riaprire con "piu' orizzonti / piu'
  caratteristiche": la direzione dell'ora successiva resta vicina al 50/50; l'idea
  diversa e' a valle (esito del trade dato un insieme di parametri,
  `references/prevedere-i-parametri.md`).

### 16.6 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
# ambiente di Hermes ripulito (pydantic): sempre davanti
# giornalieri Binance per le 7 coppie senza storico investing (una volta)
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/caricare_giornaliere_binance.py --symbols APT,ATOM,BCH,LTC,TRX,UNI,XLM
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/train_rf_proposta.py --workers 12
#   -> 4 modelli proposta_<regime>, 39.848 righe, 17 coppie, ~40 s
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_proposta.py --split train --workers 12 --portfolio --fresh
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_proposta.py --split validation --workers 12 --portfolio
#   -> reports/eval_rf_proposta.json (per coppia, mese, split; aggregati, segnali e portafoglio)
```

Moduli: `signal_engine/market_data.py` (`caratteristiche_proposta`: 36 colonne +
regime), `signal_engine/ml_filter/proposta.py` (nomi, `PropostaPredictor`,
`PropostaFilteredStrategy`), `dataset_proposta.py` (dataset dal DB), `trainer_proposta.py`.
Uscite: `reports/rf_proposta_training.json`, `reports/eval_rf_proposta.json`,
`reports/eval_rf_proposta_portfolio.json` (copia con il portafoglio).

## 17. Filtro Random Forest a modello unico sulla CRESCITA della volatilita'

Obiettivo: stesso filtro a **modello unico** di §12 (un solo `RandomForestClassifier`
per tutti e 4 i mesi, nessuna divisione per regime) ma con un bersaglio diverso:
non piu' "la direzione dell'ora successiva" bensi' **se la volatilita' dell'ora
successiva e' maggiore di quella dell'ora precedente**. Se P(crescita) >= 0,5 il
BUY passa, altrimenti si ferma; i SELL passano sempre. Idee: le stime di
volatilita' sono piu' persistenti e piu' prevedibili della direzione; le ore di
volatilita' crescente sono quelle in cui SL/TP vengono toccati davvero.

### 17.1 Dati e bersaglio

| Voce | Valore |
| --- | --- |
| Feature | le 40 colonne della tabella proposta (§16): 9 funzioni x 4 orizzonti (1h, 4h, 1d, 3d) + 4 regime uno-a-uno |
| Bersaglio | 1 se la volatilita' dell'ora t1..t1+60m (t1 = chiusura della candela oraria, ts + 60m) > volatilita' dell'ora precedente |
| Volatilita' | deviazione standard dei 60 rendimenti logaritmici al minuto (close/close precedente) nella finestra di 60 minuti; richiesti tutti i 61 close (minuto -1 incluso), altrimenti la riga si scarta |
| Righe addestramento | 39.848 (stessi 4 mesi di §16; crescita 46,7%), ultime 2 ore di ogni mese senza etichetta |
| Righe validazione | 4 mesi del secondo set (2022-06, 2023-10, 2024-04, 2025-07), 16-17 coppie, sola inferenza |
| Modello | un solo `RandomForestClassifier` (chiave `volatilita_single`), 300 alberi, profondita' 6, foglia minima 100, `max_features` sqrt, `random_state` 42 |

Tenuta interna cronologica (ultimo 30% delle ore di ogni coppia-mese, 11.985 righe):
accuratezza 53,8%, bilanciata 51,4%, AUC 0,560. Importanze in testa: `ret_1_1h`
0,191, `ret_1_4h` 0,121, `ema_diff_pct_1h` 0,090, `bb_pos_1h` 0,085,
`bb_width_pct_1h` 0,051 — il modello si appoggia soprattutto al ritorno dell'ultima
ora (la volatilita' si autoalimenta), non alle bande o agli orizzonti lunghi.

### 17.2 In campione (primo set, 4 mesi veduti dal modello)

| Mese | Regime | Base tr | Base E | Base win | Filtro tr | Filtro E | Filtro win | Vetati/BUY | Bloccati | Bloccati E | AUC label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025-09 | laterale calmo | 15 | +22,29 | 40,0% | 9 | -100,70 | 22,2% | 17/27 | 6 | +206,77 | 0,600 |
| 2026-02 | alta volatilita' | 39 | +2,95 | 35,9% | 13 | -243,65 | 7,7% | 61/70 | 26 | +126,24 | 0,612 |
| 2026-08 | rialzo pulito | 25 | +33,70 | 44,0% | 10 | +137,35 | 60,0% | 32/36 | 15 | -35,39 | 0,592 |
| 2026-11 | ribasso violento | 28 | +25,91 | 46,4% | 8 | -23,53 | 50,0% | 52/55 | 20 | +45,68 | 0,636 |
| **totale** | | **107** | **+18,85** | **41,1%** | **40** | **-72,21** | **32,5%** | **162/188** | **67** | **+73,22** | |

Filtrato: PF 0,63 contro 1,12, somma -2.888,4 bps contro +2.017,2. I 67 trade
bloccati rendono +73,2 bps (meglio della media): la soglia 0,5 fa passare solo il
14-23% delle righe e veta l'86% dei BUY; quel poco che resta e' la parte peggiore.
26 BUY senza riga (astensione) passano comunque.

### 17.3 Fuori campione (secondo set, sola inferenza)

| Mese | Regime | Base tr | Base E | Base win | Filtro tr | Filtro E | Filtro win | Vetati/BUY | Bloccati | Bloccati E | AUC label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-06 | ribasso violento | 79 | -31,56 | 34,2% | 34 | -68,31 | 29,4% | 144/157 | 45 | -3,80 | 0,560 |
| 2023-10 | rialzo pulito | 36 | -82,12 | 33,3% | 18 | -279,84 | 5,6% | 35/45 | 18 | +115,60 | 0,549 |
| 2024-04 | alta volatilita' | 58 | +98,17 | 50,0% | 24 | +248,36 | 66,7% | 98/122 | 34 | -7,86 | 0,551 |
| 2025-07 | laterale calmo | 40 | -58,68 | 32,5% | 21 | -229,69 | 9,5% | 39/41 | 19 | +130,33 | 0,554 |
| **totale** | | **213** | **-9,88** | **38,0%** | **97** | **-64,15** | **29,9%** | **316/365** | **116** | **+35,51** | |

Baseline: win 38,0%, PF 0,95, somma -2.103,4 bps. Filtrato: win 29,9%, PF 0,70,
somma -6.222,4 bps. I 116 trade bloccati rendono +35,5 bps: **il filtro veta di
nuovo soprattutto i vincenti**. Validazione del modello come classificatore
(righe del mese, etichette vere dalla volatilita' 1m): accuratezza 52,1-53,5%,
AUC 0,549-0,560 — appena sopra il caso (0,50), e nessun mese in cui il veto
guadagni stabilmente.

**Rendimento sul capitale** (portafoglio 100 EUR, allocazione = capitale / limite di
posizioni aperte insieme, 4 mesi per set; massima perdita dal picco fra parentesi):

| Limite posizioni | Addestramento base | Addestramento filtro | Validazione base | Validazione filtro |
| ---: | ---: | ---: | ---: | ---: |
| 1 (un trade alla volta) | +11,42% (-20,8%) | -16,83% (-21,0%) | -4,18% (-30,6%) | **-41,03%** (-47,6%) |
| 2 (meta' capitale per trade) | +2,30% (-14,9%) | -11,10% (-16,7%) | -25,68% (-31,5%) | **-32,00%** (-34,6%) |
| 20 (5% del capitale per trade) | +0,93% (-2,3%) | -1,79% (-2,4%) | -3,73% (-4,7%) | **-5,49%** (-5,6%) |

### 17.4 Lettura e limiti

- Cambiare il bersaglio da direzione a **crescita della volatilita'** non salva il
  filtro: in campione l'expectancy passa da +18,85 a -72,21 bps (peggio di §12),
  fuori campione da -9,88 a -64,15 bps. Sui 100 EUR toglie 41 EUR su un trade alla
  volta in validazione.
- Il modello indovina la crescita di volatilita' un po' meglio del caso (AUC
  0,55-0,56 fuori campione, 0,59-0,64 sul train veduto): la volatilita' e' un poco
  prevedibile. Il difetto non e' li': **volatilita' crescente non equivale a trade
  buono** per questa strategia (EMA 5/13 sep 30, SL 1,8 ATR, TP 3,5 ATR) — le ore
  ad alta volatilita' sono quelle in cui il segnale ha gia' un'espectancy bassa o
  in cui SL e TP vengono toccati in entrambi i sensi. Il veto a soglia 0,5 seleziona
  il 14-23% delle ore e scarta proprio le ore che rendevano.
- Soglia 0,5 non bilanciata: solo il 14-23% delle righe ha P >= 0,5 contro il 44-48%
  di crescita reale. Un modello calibrato o una soglia piu' bassa passerebbe piu'
  trade, ma sposterebbe soltanto il confine, non la qualita' della selezione.
- 49 BUY su 365 in validazione (26 su 188 in addestramento) passano senza veto per
  riga mancante (primi ~5 giorni del mese).
- Verdetto: **non confermato**. Anche il bersaglio volatilita' non giustifica il
  filtro; la strada resta a valle (esito del trade dato un insieme di parametri,
  `references/prevedere-i-parametri.md`), non sul prevedere un carattere dell'ora.

### 17.5 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/train_rf_volatilita.py --workers 12
#   -> modello volatilita_single, 39.848 righe, 17 coppie, 4 mesi di addestramento, ~50 s
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_volatilita.py --split train --workers 12 --portfolio --fresh
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_volatilita.py --split validation --workers 12 --portfolio
#   -> reports/eval_rf_volatilita.json (per coppia, mese, split; aggregati, segnali, portafoglio e AUC del label)
```

Moduli: `signal_engine/ml_filter/volatilita.py` (`VOLATILITA_FEATURE_NAMES`,
`VolatilitaPredictor`, `VolatilitaFilteredStrategy`),
`dataset_volatilita.py` (`vol_finestra`, `mese`, `training_dataset_volatilita`),
`trainer_volatilita.py`. Uscite: `reports/rf_volatilita_training.json`,
`reports/eval_rf_volatilita.json`. Ogni coppia-mese in eval costa ~2-4 min di
query (caratteristiche proposta + 43.200 candele 1m lette dal DB per coppia-mese,
con 12 processi insieme): ~15 min per l'intero split.

---

## 18. Filtro Random Forest sul BIAS DI ESCURSIONE: 36 colonne senza regime, tre casi, validazione, portafoglio e soglie

Obiettivo: verificare se il prezzo, nell'ora successiva a t1, tende a salire **piu' di
quanto scende**. Bersaglio nuovo, che non guarda al solo ritorno:
`bias = (salita - discesa) / (salita + discesa)` dove `salita = M - P`, `discesa = P - m`,
`P` = prezzo a t1, `M` e `m` = massimo e minimo di `[t1, t1+60m)` (candele 1m chiuse).
Bias > 1/3 vuol dire salita > 2 volte la discesa. Su 97.608 ore di storico: bias > 1/3 nel
34,5% delle ore, bias > 1/2 nel 27,3%, bias < -1/3 nel 35%. Un'ora senza escursione
(M = m) non ha bias e si scarta.

In piu' si **tolgono le 4 colonne `regime_*`** dalla tabella proposta (da 40 a 36
colonne): erano valori calcolati sul mese intero, quindi noti solo dopo aver visto come
il mese e' andato (ex-post) e non generalizzabili. Restano 9 funzioni x 4 orizzonti
(1h, 4h, 1d, 3d). Anche il filtro volatilita' (`volatilita_single`) e' stato riaddestrato
sulle 36 colonne: AUC 0,559 sul test di tenuta, 51,6% bilanciata, in campione come prima.

### 18.1 Dati e bersaglio

| Voce | Valore |
| --- | --- |
| Feature | 36 colonne della tabella proposta: 9 funzioni x 4 orizzonti (1h, 4h, 1d, 3d), **senza** le 4 `regime_*` |
| Bersaglio | caso2: bias > 1/3 (34,7%); caso3: bias > 1/2 (27,7%); specchio: bias < -1/3 (36,6%) |
| Righe | 39.848 (4 mesi di addestramento, 17 coppie); ultime 2 ore di ogni mese senza etichetta |
| Validazione | 4 mesi del secondo set (2022-06, 2023-10, 2024-04, 2025-07), 40.480 righe, sola inferenza |
| Modelli | 3 `RandomForestClassifier` (chiavi `escursione_caso2`, `escursione_caso3`, `escursione_specchio`), 300 alberi, profondita' 6, foglia minima 100, `max_features` sqrt, `random_state` 42 |
| Regola d'ingresso | un BUY passa solo se P(caso) >= soglia; i SELL passano sempre; riga mancante = astensione (passa) |

Tenuta interna cronologica (ultimo 30% delle ore di ogni coppia-mese, 11.985 righe):

| Caso | Base rate | Accuracy | Bilanciata | AUC |
| --- | ---: | ---: | ---: | ---: |
| caso2 (bias > 1/3) | 34,69% | 66,17% | 50,0% | 0,4789 |
| caso3 (bias > 1/2) | 27,66% | 73,43% | 50,0% | 0,4779 |
| specchio (bias < -1/3) | 36,62% | 62,86% | 50,0% | 0,4921 |

L'accuratezza alta e' la maggioranza «no»; la bilanciata sta esattamente a 50% e l'AUC
sotto 0,5: **il modello indovina meno del caso**. Importanze in testa per il caso2:
`bb_pos_1h` 0,089, `ret_1_1h` 0,067, `rsi_14_1h` 0,055, `ema_diff_pct_1h` 0,046 — pesano
solo le colonne a 1h.

### 18.2 Caso2 in campione (primo set, 4 mesi veduti dal modello)

| Mese | Regime | Base tr | Base E [bps] | Filtro tr | Filtro E [bps] | Vetati/BUY | Astens. | Acc. label | Base rate | AUC label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025-09 | laterale calmo | 28 | -123,53 | 21 | -208,25 | 10/17 | 7 | 66,3% | 33,7% | 0,604 |
| 2026-02 | alta volatilita' | 55 | -11,17 | 34 | -60,19 | 21/26 | 5 | 64,1% | 35,9% | 0,614 |
| 2026-08 | rialzo pulito | 26 | +66,36 | 10 | -45,14 | 16/16 | 0 | 63,6% | 36,4% | 0,596 |
| 2026-11 | ribasso violento | 24 | +9,83 | 12 | -50,51 | 20/21 | 1 | 67,2% | 32,8% | 0,620 |
| **totale** | | **133** | **-15,88** | **77** | **-97,11** | **67/80** | **13** | **65,3%** | **34,7%** | **0,608** |

Base: win 33,8%, PF 0,91, somma -2.112,3 bps. Filtrato: win 23,4%, PF 0,57, somma
-7.477,3 bps. Con soglia 0,5 il modello **non accende mai** (colonna «Pred. sì» = 0,0%
delle ore): veta 67 BUY su 80 e lascia passare i 13 in astensione (feature mancante).

### 18.3 Caso2 fuori campione (secondo set, sola inferenza)

| Mese | Regime | Base tr | Base E [bps] | Base win | Filtro tr | Filtro E [bps] | Filtro win | Vetati/BUY | Astens. | Acc. label | Base rate | AUC label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-06 | ribasso violento | 70 | +26,40 | 38,6% | 29 | +98,24 | 44,8% | 69/74 | 5 | 64,8% | 35,1% | 0,511 |
| 2023-10 | rialzo pulito | 18 | -85,36 | 33,3% | 12 | -245,43 | 8,3% | 7/14 | 7 | 64,5% | 35,5% | 0,515 |
| 2024-04 | alta volatilita' | 59 | -13,25 | 33,9% | 23 | +29,11 | 39,1% | 48/57 | 9 | 66,4% | 33,6% | 0,502 |
| 2025-07 | laterale calmo | 56 | +0,41 | 42,9% | 30 | -70,10 | 33,3% | 29/31 | 2 | 65,3% | 34,8% | 0,500 |
| **totale** | | **203** | **-2,20** | **37,9%** | **94** | **-16,27** | **35,1%** | **153/176** | **23** | **65,2%** | **34,8%** | **0,507** |

Base: PF 0,99, somma -446,5 bps. Filtrato: PF 0,92, somma -1.529,8 bps. L'AUC fuori
campione (0,500-0,515, media pesata 0,507 su 68 coppie-mese) e' **il caso**: il 0,608
del training era memoria del campione (l'holdout interno dava 0,479). Pred. sì 0,0% in
tutti e 4 i mesi; 153 BUY vetati su 176, 23 in astensione.

### 18.4 Portafoglio: capitale 100 EUR, limiti di posizioni aperte

Conto unico, allocazione = equity / limite, segnali in eccesso saltati (non messi in coda);
4 mesi per set, base contro filtro. Posizioni aperte insieme al massimo: 7 (training),
8 (validazione), quindi col limite 20 nessun trade si salta.

| Limite | Train base | Train filtro | Val. base | Val. filtro |
| ---: | ---: | ---: | ---: | ---: |
| 1 (un trade alla volta) | -20,29% (57 tr) | -32,90% (37 tr) | -29,58% (80 tr) | -19,01% (44 tr) |
| 2 (meta' capitale per trade) | -5,80% (94 tr) | -17,95% (56 tr) | -2,88% (136 tr) | -23,71% (72 tr) |
| 20 (5% del capitale per trade) | -1,10% (133 tr, DD 3,55%) | -3,70% (77 tr, DD 4,22%) | -0,29% (203 tr, DD 4,00%) | -0,80% (94 tr, DD 3,47%) |

### 18.5 Soglia di decisione: la distribuzione delle probabilita' e i tentativi da 0,5 a 0,2

La soglia 0,5 e' un taglio a valle che si cambia senza riaddestrare. Sull'ora di ogni
segnale BUY con feature il caso2 restituisce:

| Split | Segnali BUY con feature | min | q25 | mediana | q75 | q90 | max | sopra 0,5 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| training | 45 | 0,2871 | 0,3349 | 0,3484 | 0,3672 | 0,3889 | 0,4133 | **0** |
| validazione | 92 | 0,3103 | 0,3389 | 0,3535 | 0,3758 | 0,3909 | 0,4069 | **0** |

Tutta la massa sta fra 0,29 e 0,41: la soglia 0,5 non e' «severa», e' **spenta**. Sweep
a valle (un trade base resta se e' SELL, o se e' BUY senza feature, o se P >= soglia;
stima rapida, non rifa' la catena: con 0,5 da' 80 trade in training contro i 77 dell'eval
vera — differenza 1-3 trade):

| Soglia | Train tr | Train E [bps] | Train win | Train PF | Train reso% | Val. tr | Val. E [bps] | Val. win | Val. PF | Val. reso% |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| *(base, nessun filtro)* | 133 | -15,88 | 33,8% | 0,91 | -1,10 | 203 | -2,20 | 37,9% | 0,99 | -0,29 |
| 0,50 | 80 | -88,93 | 23,8% | 0,60 | -3,52 | 93 | -21,42 | 34,4% | 0,90 | -1,03 |
| 0,45 | 80 | -88,93 | 23,8% | 0,60 | -3,52 | 93 | -21,42 | 34,4% | 0,90 | -1,03 |
| 0,40 | 82 | -75,26 | 25,6% | 0,65 | -3,07 | 94 | -15,60 | 35,1% | 0,92 | -0,77 |
| 0,35 | 107 | -29,22 | 31,8% | 0,85 | -1,59 | 150 | -24,66 | 34,0% | 0,88 | -1,89 |
| 0,30 | 132 | -13,67 | 34,1% | 0,92 | -0,94 | 203 | -2,20 | 37,9% | 0,99 | -0,29 |
| 0,25 | 133 | -15,88 | 33,8% | 0,91 | -1,10 | 203 | -2,20 | 37,9% | 0,99 | -0,29 |
| 0,20 | 133 | -15,88 | 33,8% | 0,91 | -1,10 | 203 | -2,20 | 37,9% | 0,99 | -0,29 |

### 18.6 Lettura e limiti

- **Bersaglio nuovo, esito vecchio**: il bias di escursione non si prevede (AUC 0,4789
  in holdout, 0,507 in validazione). Sull'expectancy: in campione da -15,88 a -97,11 bps,
  fuori campione da -2,20 a -16,27; sul capitale a 20 posizioni da -0,29% a -0,80%.
- **La soglia non salva**: abbassandola da 0,5 a 0,2 si passa da 93 a 203 trade in
  validazione ma l'expectancy torna esattamente quella di base — e gia' a 0,30 coincide
  con la base perche' il minimo delle probabilita' e' 0,31. In training l'unico valore
  diverso dalla base (0,30) toglie 1 trade e sposta l'E di +2,2 bps: nulla.
- **Il filtro non seleziona**: con 0,40 in validazione passa il 46% dei BUY con E -15,60
  contro -2,20 di base; con 0,35 E -24,66. Veta i vincenti.
- **Rimozione delle `regime_*`**: fatta, e il filtro volatilita' resta quello che era
  (AUC 0,559); l'effetto sulla tabella proposta e' stato riaddestrato.
- Limiti: la somma dei bps non e' il rendimento (per quello §18.4, portafoglio);
  lo sweep §18.5 e' una stima a valle, non una simulazione; 4 mesi per set.
- Verdetto: **non confermato**. La quinta forma del filtro Random Forest (bias di
  escursione) si chiude come le altre quattro: si lascia spenta in config.

### 18.7 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/train_rf_escursione.py --cases caso2,caso3,specchio --workers 12
#   -> models/escursione_{caso2,caso3,specchio}.joblib|json, reports/rf_escursione_training.json (~1 min)
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split train --workers 12
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split validation --workers 12
#   -> reports/eval_rf_escursione.json (~16 min per split)
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/portfolio_escursione.py --caso caso2 --split train --limits 1,2,20 --capital 100 --workers 12
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/portfolio_escursione.py --caso caso2 --split validation --limits 1,2,20 --capital 100 --workers 12
#   -> reports/portfolio_escursione.json (~4 min per split)
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/sweep_soglia_escursione.py --split train --soglie 0.5,0.45,0.4,0.35,0.3,0.25,0.2 --workers 12
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/sweep_soglia_escursione.py --split validation --soglie 0.5,0.45,0.4,0.35,0.3,0.25,0.2 --workers 12
#   -> reports/sweep_soglia_escursione.json (~2 min per split)
```

Moduli: `signal_engine/ml_filter/dataset_escursione.py` (`bias_escursione`, `mese`,
`training_dataset_escursione`), `escursione.py` (`EscursionePredictor`,
`EscursioneFilteredStrategy`), `trainer_escursione.py`; `proposta.py` con le 36 colonne
(senza `regime_*`). Script: `scripts/train_rf_escursione.py`,
`scripts/eval_rf_escursione.py`, `scripts/portfolio_escursione.py`,
`scripts/sweep_soglia_escursione.py`. Uscite: `reports/rf_escursione_training.json`,
`reports/eval_rf_escursione.json`, `reports/portfolio_escursione.json`,
`reports/sweep_soglia_escursione.json`.

## 19. Filtro RF sul bias di escursione a 3 GIORNI (72 ore)

Obiettivo: lo stesso bersaglio della sezione 18 (bias di escursione), ma con la finestra
spostata da 1 ora a **3 giorni**: `bias = (salita - discesa) / (salita + discesa)` su
`[t1, t1+72h)`, cioe' 72 barre orarie aggregate dai minuti, `P` = apertura della prima ora.
`caso2` = bias > 1/3 (salita > 2x discesa), `caso3` = bias > 1/2, `specchio` = bias < -1/3.
Motivo: l'orizzonte a un'ora non ha segnale (AUC 0,507 in validazione); 3 giorni e' fra gli
orizzonti che la letteratura indica come meglio coperti dagli indicatori tecnici.

### 19.1 Dati e bersaglio

| Voce | Valore |
| --- | --- |
| Feature | 36 colonne della tabella proposta (9 funzioni x 4 orizzonti), senza `regime_*` |
| Bersaglio | bias delle 72 ore `[t1, t1+72h)`: caso2 > 1/3, caso3 > 1/2, specchio < -1/3 |
| Righe | 35.020 (4 mesi di addestramento, 17 coppie); le ultime 72 ore di ogni mese restano senza etichetta |
| Validazione | 35.723 righe, 4 mesi del secondo set, sola inferenza |
| Modelli | 3 `RandomForestClassifier` (`escursione3g_caso2`, `_caso3`, `_specchio`), 300 alberi, profondita' 6, foglia minima 100, `max_features` sqrt, `random_state` 42 |
| Embargo | 72 ore tra train e test nell'holdout interno: le etichette guardano 72 ore avanti |
| Regola d'ingresso | un BUY passa solo se P(caso) >= soglia (base rate del modello); i SELL passano sempre |

Holdout interno cronologico (ultimo 30% delle ore di ogni coppia-mese, dopo l'embargo),
5.644 righe:

| Caso | Base rate | Accuracy | Bilanciata | AUC |
| --- | ---: | ---: | ---: | ---: |
| caso2 (bias > 1/3) | 35,91% | 58,38% | 47,64% | 0,5626 |

### 19.2 Caso2 in campione (primo set, 4 mesi veduti dal modello)

| Mese | Regime | Base tr | Base E [bps] | Base win | Filtro tr | Filtro E [bps] | Filtro win | Vetati/BUY | Astens. | Acc. label | Base rate | Pred. si' | AUC label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025-09 | laterale calmo | 28 | -123,53 | 21,4% | 26 | -139,96 | 19,2% | 4/16 | 7 | 69,0% | 41,9% | 66,1% | 0,902 |
| 2026-02 | alta volatilita' | 55 | -11,17 | 34,5% | 49 | +13,39 | 38,8% | 6/26 | 5 | 82,6% | 34,7% | 47,1% | 0,922 |
| 2026-08 | rialzo pulito | 26 | +66,36 | 42,3% | 15 | -7,87 | 33,3% | 12/16 | 0 | 78,7% | 39,8% | 52,1% | 0,899 |
| 2026-11 | ribasso violento | 24 | +9,83 | 37,5% | 17 | +22,23 | 35,3% | 8/19 | 1 | 87,7% | 17,5% | 17,2% | 0,900 |
| **totale** | | **133** | **-15,88** | **33,8%** | **107** | **-25,45** | **32,7%** | **30/77** | **13** | **79,4%** | **33,5%** | **45,6%** | **0,905** |

Base: somma -2.112,3 bps, PF 0,91. Filtrato: somma -2.722,9 bps, PF 0,87.

### 19.3 Caso2 fuori campione (secondo set, sola inferenza)

| Mese | Regime | Base tr | Base E [bps] | Base win | Filtro tr | Filtro E [bps] | Filtro win | Vetati/BUY | Astens. | Acc. label | Base rate | Pred. si' | AUC label |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-06 | ribasso violento | 70 | +26,40 | 38,6% | 48 | +43,75 | 39,6% | 27/73 | 5 | 47,1% | 30,9% | 46,9% | 0,446 |
| 2023-10 | rialzo pulito | 18 | -85,36 | 33,3% | 14 | -173,41 | 21,4% | 5/14 | 7 | 55,2% | 49,7% | 73,6% | 0,585 |
| 2024-04 | alta volatilita' | 59 | -13,25 | 33,9% | 40 | -38,36 | 30,0% | 22/52 | 9 | 46,1% | 24,1% | 55,3% | 0,452 |
| 2025-07 | laterale calmo | 56 | +0,41 | 42,9% | 33 | -49,45 | 36,4% | 24/31 | 2 | 60,2% | 52,5% | 42,0% | 0,666 |
| **totale** | | **203** | **-2,20** | **37,9%** | **135** | **-25,88** | **34,1%** | **78/170** | **23** | **52,4%** | **39,7%** | **54,7%** | **0,540** |

Base: somma -446,5 bps, PF 0,99. Filtrato: somma -3.494,1 bps, PF 0,87 (67 coppie-mese su 67
con AUC calcolabile, 35.723 righe).

**Il divario e' la memoria**: 0,905 in campione contro 0,540 fuori (holdout interno 0,563,
stesso livello). Con 4 mesi e 17 coppie correlate (correlazione fra coppie rho = 0,71, quindi
~1,4 esperimenti indipendenti) le finestre indipendenti sono ~50: si distingue dal caso solo
un segnale fortissimo (AUC >= 0,71). Il 0,540 misurato e' indistinguibile dalla fortuna; con
24-36 mesi si scende a 0,59-0,57 e la domanda diventa decidibile.

### 19.4 Portafoglio: capitale 100 EUR, limiti di posizioni aperte

Conto unico, allocazione = equity / limite, segnali in eccesso saltati; posizioni aperte
insieme al massimo 7 (training, media 0,25) e 8 (validazione, media 0,12): col limite 20
nessun trade si salta.

| Limite | Train base | Train filtro | Val. base | Val. filtro |
| ---: | ---: | ---: | ---: | ---: |
| 1 | -20,29% (57 tr, DD 30,14%) | -23,89% (53 tr, DD 38,44%) | -29,58% (80 tr, DD 49,19%) | -38,43% (62 tr, DD 44,81%) |
| 2 | -5,80% (94 tr) | -4,18% (78 tr) | -2,88% (136 tr) | -24,61% (100 tr) |
| 20 (5% del capitale per trade) | -1,10% (133 tr, DD 3,55%) | -1,39% (107 tr, DD 3,22%) | -0,29% (203 tr, DD 4,00%) | -1,78% (135 tr, DD 4,03%) |

### 19.5 Lettura e limiti

- **A orizzonte lungo il filtro non cambia la sostanza**: in validazione l'expectancy passa
  da -2,20 a -25,88 bps e il capitale a 20 posizioni da -0,29% a -1,78%; in training da
  -1,10% a -1,39%. Veta il 46% dei BUY in validazione (78/170) e il 39% in training (30/77).
- **Il modello e' bravo solo dove ha guardato**: 0,905 e 79,4% di risposte giuste sui mesi
  di addestramento, 0,540 e 52,4% su quelli nuovi; la bilanciata (holdout, 47,6%) racconta
  che il 79% e' la maggioranza «no» (tasso di base 33,5%).
- Limiti: 4 mesi per set; l'holdout interno e' dello stesso periodo del training (stesso
  mercato), l'unica prova esterna e' la validazione; la somma in bps non e' il rendimento
  (per quello §19.4).

### 19.6 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/train_rf_escursione.py --cases caso2,caso3,specchio --workers 12
#   -> models/escursione3g_{caso2,caso3,specchio}.joblib|json, reports/rf_escursione3g_training.json (~1 min)
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split train --fresh --workers 8 --out reports/eval_rf_escursione3g_train.json
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split validation --fresh --workers 8 --out reports/eval_rf_escursione3g.json
#   -> reports/eval_rf_escursione3g_train.json, reports/eval_rf_escursione3g.json
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/portfolio_escursione.py --caso caso2 --split train --limits 1,2,20 --capital 100 --workers 6 --out reports/portfolio_escursione3g_train.json
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/portfolio_escursione.py --caso caso2 --split validation --limits 1,2,20 --capital 100 --workers 6 --out reports/portfolio_escursione3g_val.json
#   -> reports/portfolio_escursione3g_train.json, reports/portfolio_escursione3g_val.json
```

## 20. Prova 2+3 — regolarizzazione forte e finestre non sovrapposte (passo 72 ore), 18/12 ore 23

Domanda della prova: il divario 0,905 in campione / 0,540 in validazione della sezione 19 era
*memoria* (le 72 righe di un'ora e della successiva guardano quasi la stessa finestra di 72 ore)?
Se dopo aver tolto al modello la capacita' di memorizzare resta segnale, lo si vedra' in
validazione; se resta solo il caso, il 0,540 era memoria.

Due leve, tutte e due in un giro solo:

| Leva | Valore |
| --- | --- |
| Regolarizzazione | `max_depth` 3, `min_samples_leaf` 30, `max_features` 4 (4 colonne per spacco su 36) |
| Passo delle righe | 1 riga ogni 72 ore per coppia-mese (`passo_ore=72`: finestre non sovrapposte) |
| Alberi | 300, `random_state` 42 |
| Caso | caso2 = bias > 1/3 nelle 72 ore dopo t1 |
| Righe | **527** (17 coppie x 4 mesi), prima 35.020 |
| Soglia d'ingresso | base rate del modello = 0,3529 |
| Inferenza | a **ogni ora** (35.020 + 35.723 righe): differenza voluta, le righe decimate servono a regolarizzare l'addestramento, non a cambiare la griglia di trading |

Modelli: `signal_engine/ml_filter/models/reg/escursione3g_caso2.{joblib,json}` (cartella
separata: i modelli della sezione 19 non sono stati toccati). Uscite:
`reports/rf_escursione3g_reg_training.json`, `reports/eval_rf_escursione3g_reg.json`.

### 20.1 Qualita' delle risposte

| Vista | Righe | Acc. | Tasso base | Pred. si' | Acc. bilanciata | AUC | Coppie con AUC |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Holdout 70/30, passo 72h | 136 | 74,30% | 35,29% | - | 48,60% | 0,581 | - |
| In campione, tutte le ore | 35.020 | 60,25% | 33,51% | 31,17% | - | 0,587 | 68/68 |
| Validazione, tutte le ore | 35.723 | 50,40% | 39,69% | 32,73% | - | **0,441** | 67/67 |

Da confrontare con la sezione 19: in campione l'AUC scende da 0,905 a 0,587 e in validazione
da 0,540 a 0,441. Il modello regolarizzato **sbaglia piu' del caso** fuori campione.

### 20.2 Addestramento, mese per mese (4 mesi veduti, in campione)

| Mese | Regime | Base tr | Base E | Base win | Filtro tr | Filtro E | Filtro win | Vetati/BUY | Astens. | Acc. | Tasso base | Pred. si' | AUC |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2025-09 | laterale calmo | 28 | -123,53 | 21,4% | 24 | -188,30 | 12,5% | 5/16 | 7 | 46,9% | 41,9% | 33,6% | 0,373 |
| 2026-02 | alta volatilita' | 55 | -11,17 | 34,5% | 44 | -28,53 | 34,1% | 14/28 | 5 | 68,4% | 34,7% | 23,0% | 0,680 |
| 2026-08 | rialzo pulito | 26 | +66,36 | 42,3% | 12 | -67,05 | 25,0% | 13/15 | 0 | 59,6% | 39,8% | 31,4% | 0,593 |
| 2026-11 | ribasso violento | 24 | +9,83 | 37,5% | 19 | +30,17 | 36,8% | 10/19 | 1 | 66,8% | 17,5% | 35,9% | 0,711 |
| **totale** | | **133** | **-15,88** | **33,8%** | **99** | **-60,66** | **28,3%** | **42/78** | **13** | **60,25%** | **33,51%** | **31,17%** | **0,587** |

Base: PF 0,91, somma -2.112,3 bps. Filtro: PF 0,71, somma -6.005,7 bps. Segnali 181
(BUY 78, vetati 42, astensioni 13).

### 20.3 Validazione, mese per mese (4 mesi nuovi, sola inferenza)

| Mese | Regime | Base tr | Base E | Base win | Filtro tr | Filtro E | Filtro win | Vetati/BUY | Astens. | Acc. | Tasso base | Pred. si' | AUC |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 2022-06 | ribasso violento | 70 | +26,40 | 38,6% | 43 | +43,13 | 39,5% | 32/73 | 5 | 53,0% | 30,9% | 36,9% | 0,479 |
| 2023-10 | rialzo pulito | 18 | -85,36 | 33,3% | 12 | -245,42 | 8,3% | 6/14 | 7 | 48,5% | 49,6% | 31,9% | 0,456 |
| 2024-04 | alta volatilita' | 59 | -13,25 | 33,9% | 35 | -50,83 | 28,6% | 28/53 | 9 | 54,8% | 24,1% | 30,3% | 0,388 |
| 2025-07 | laterale calmo | 56 | +0,41 | 42,9% | 36 | -95,42 | 30,6% | 23/32 | 2 | 45,8% | 52,5% | 32,2% | 0,444 |
| **totale** | | **203** | **-2,20** | **37,9%** | **126** | **-50,04** | **31,0%** | **89/172** | **23** | **50,40%** | **39,69%** | **32,73%** | **0,441** |

Base: PF 0,99, somma -446,5 bps. Filtro: PF 0,76, somma -6.305,0 bps. Segnali 360
(BUY 172, vetati 89, astensioni 23).

### 20.4 Portafoglio (capitale 100 EUR; max posizioni aperte insieme: 7 training, 8 validazione)

| Limite | Train base tr | Train base reso. | MaxDD | Train filtro tr | Train filtro reso. | MaxDD | Val. base tr | Val. base reso. | MaxDD | Val. filtro tr | Val. filtro reso. | MaxDD |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 57 | -20,29% | 30,14% | 46 | -34,20% | 41,85% | 80 | -29,58% | 49,19% | 55 | -29,03% | 36,56% |
| 2 | 94 | -5,80% | 17,83% | 71 | -19,04% | 27,17% | 136 | -2,88% | 27,69% | 89 | -25,32% | 34,84% |
| 8 | 133 | -2,89% | 8,71% | 99 | -7,42% | 10,01% | 203 | -0,96% | 9,75% | 126 | -7,85% | 13,22% |
| 20 | 133 | -1,10% | 3,55% | 99 | -2,99% | 4,09% | 203 | -0,29% | 4,00% | 126 | **-3,15%** | 5,47% |

Con il limite 20 nessun trade si salta (max 8 aperti insieme): e' il caso «nessun vincolo», 5 EUR
di capitale per trade. Il limite 8 e' quello realistico.

### 20.5 Lettura e limiti

- **Risposta alla domanda**: si', il divario 0,905 / 0,540 era memoria. Tolta la memoria
  (527 righe, alberi a 3 livelli), fuori campione l'AUC scende a 0,441 — sotto il caso — e il
  filtro fa piu' danni di prima (E -50,04 bps contro -25,88; capitale a 20 posizioni -3,15%
  contro -1,78%). Anche in campione il filtro peggiora (E -60,66 contro -15,88).
- **Due leve in un giro solo**: parametri rigidi *e* passo 72h insieme: non si sa quale delle
  due abbia fatto crollare l'AUC. Per separarle servono due giri (passo 72h con parametri della
  sezione 19; parametri rigidi con tutte le ore).
- **Potenza**: con 527 righe si distingue dal caso solo un segnale enorme (AUC >= 0,57-0,58);
  per 0,55 servono ~1.000 righe, per 0,52 ~6.000. Quindi 0,441 non prova «il segnale non esiste»:
  prova che con questi dati e questi parametri non c'e' nulla di misurabile.
- **La configurazione di ieri «fece meglio»** (AUC 0,540, capitale -1,78%) ma restava perdente
  uguale: filtro contro base -0,29%, e 0,54 e' il 54% di probabilita' di ordinare bene.
- Per riaprire la domanda: 24-36 mesi di dati (indipendenza fra coppie rho = 0,71: i 4 mesi
  valgono ~1,4 esperimenti indipendenti).
- **Costo dell'inferenza ora**: `prob()` predice una riga alla volta e il modello ha `n_jobs=-1`:
  ~151 ms per riga (89,7 s per 593 righe) contro 0,16 s per le stesse 593 righe predette in
  blocco (con `n_jobs=1`: 0,058 s). Il log di un training e' 24 MB di avvisi sklearn ripetuti.

### 20.6 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
M=signal_engine/ml_filter/models/reg
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/train_rf_escursione.py --cases caso2 --depth 3 --leaf 30 --max-features 4 --step-hours 72 --workers 8 --models-dir $M --out reports/rf_escursione3g_reg_training.json
#   -> models/reg/escursione3g_caso2.joblib|json, reports/rf_escursione3g_reg_training.json (~2 min)
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split train --fresh --portfolio --limits 1,2,8,20 --workers 8 --models-dir $M --out reports/eval_rf_escursione3g_reg.json
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split validation --portfolio --limits 1,2,8,20 --workers 8 --models-dir $M --out reports/eval_rf_escursione3g_reg.json
#   -> reports/eval_rf_escursione3g_reg.json (splits train e validation, con portafoglio)
```

## 21. Separazione delle leve — passo 72 ore con i parametri della sezione 19 (depth 6, foglia 100, sqrt), 19/12 ore 00

### 21.1 Che cosa cambia

Solo i tre parametri di generalizzazione, riportati a quelli della sezione 19: `max_depth` **6**,
`min_samples_leaf` **100**, `max_features` **sqrt**. Restano passo 72 ore (527 righe) e gli stessi
4 mesi (train 2025-09, 2026-02, 2026-08, 2026-11; validazione 2025-07, 2024-04, 2023-10, 2022-06).
Serve a separare l'effetto dei parametri da quello del campionamento, cambiati insieme nella
sezione 20. Modello in `signal_engine/ml_filter/models/step72/`, report
`reports/rf_escursione3g_step72_training.json`, eval `reports/eval_rf_escursione3g_step72.json`.
Il modello della sezione 20 (`models/reg/`) non e' stato toccato.

### 21.2 Addestramento, mese per mese (4 mesi veduti, in campione)

| Cosa | Valore |
|---|---:|
| Righe per il check etichette | 35.020 |
| AUC (media pesata, 68/68 coppie) | 0,5722 |
| Acc. / tasso di base / pred. «sale» | 55,65% / 33,51% / 40,15% |
| Holdout 136 righe — AUC | 0,726 (acc 76,5%, bilanciata 50,0%) |
| Trade base → filtro | 133 → 102 |
| E [bps] | −15,88 → **−24,95** |
| Vincenti | 33,8% → 32,4% |
| Profit factor | 0,91 → 0,87 |
| Somma [bps] | −2.112,3 → −2.545,3 |
| Segnali / BUY / vetati / astensione | 180 / 77 / 32 / 13 |

### 21.3 Validazione (4 mesi nuovi, sola inferenza)

| Cosa | Valore |
|---|---:|
| Righe per il check etichette | 35.723 |
| AUC (media pesata, 67/67 coppie) | **0,4467** |
| Acc. / tasso di base / pred. «sale» | 49,21% / 39,69% / 34,79% |
| Trade base → filtro | 203 → 133 |
| E [bps] | −2,20 → **−61,61** |
| Vincenti | 37,9% → 29,3% |
| Profit factor | 0,99 → 0,71 |
| Somma [bps] | −446,5 → **−8.194,1** |
| Segnali / BUY / vetati / astensione | 358 / 172 / 86 / 23 |

### 21.4 Portafoglio (capitale 100 EUR, rendimento %)

| Limite | Train base | Train filtro | Valid. base | Valid. filtro |
|---:|---:|---:|---:|---:|
| 1 | −20,29 | −22,61 | −29,58 | −26,47 |
| 2 | −5,80 | −7,33 | −2,88 | **−29,62** |
| 8 | −2,89 | −3,39 | −0,96 | **−9,99** |
| 20 | −1,10 | −1,31 | −0,29 | **−4,06** |

MaxDD filtro, validazione: 36,3% (1 pos.), 36,7% (2), 15,5% (8), 6,5% (20); base: 49,2%, 27,7%,
9,8%, 4,0%.

### 21.5 Lettura e limiti

- **L'holdout 0,726 era fortuna su 136 righe**: sugli stessi mesi, in validazione, l'AUC e'
  0,447 (sotto il caso). La separazione delle leve e' servita: i parametri della sezione 19
  **non** salvano il passo 72 ore. La perdita non era la regolarizzazione.
- **In entrambi i set il filtro peggiora**: in campione −24,95 contro −15,88 bps; in validazione
  −61,61 contro −2,20. In validazione il capitale a 20 posizioni passa da −0,29% a −4,06% e a
  8 posizioni da −0,96% a −9,99%.
- **Potenza**: 527 righe addestrate; in validazione 35.723 righe di check. La lezione operativa
  resta quella della sezione 20: con questi dati e queste colonne non c'e' segnale misurabile.
  Per riaprire la domanda servono 24-36 mesi di dati (indipendenza fra coppie rho = 0,71) o
  colonne nuove (vedi elenco studi accademici: momentum settimanale, order flow imbalance, basis
  dei futures, ricerche Google).
- Filtro lasciato spento (`ml_filter.enabled: false`).

### 21.6 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
M=signal_engine/ml_filter/models/step72
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/train_rf_escursione.py --cases caso2 --depth 6 --leaf 100 --max-features sqrt --step-hours 72 --workers 8 --models-dir $M --out reports/rf_escursione3g_step72_training.json
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split train --fresh --portfolio --limits 1,2,8,20 --workers 8 --models-dir $M --out reports/eval_rf_escursione3g_step72.json
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/eval_rf_escursione.py --caso caso2 --split validation --portfolio --limits 1,2,8,20 --workers 8 --models-dir $M --out reports/eval_rf_escursione3g_step72.json
#   -> reports/eval_rf_escursione3g_step72.json (splits train e validation, con portafoglio)
```

## 22. Strategia giornaliera su indici e commodity — primo giro, 19/12 ore 01

### 22.1 Che cos'e'

Il bot a minuti (cripto) e' chiuso: si cambia orizzonte. Candele **giornaliere** da
`ASSET_VALORI` (fonte `investing`), 19 strumenti: 14 indici (sp500, nasdaq100, dowjones,
dax40, eurostoxx50, ftsemib, cac40, ibex35, stoxxeurope600, aus200, hsi, kospi, n225, nsei)
e 5 commodity (gold, silver, oil, natural-gas, copper). Etichetta: **domani sale**
(close(t+1) > close(t)). Trade simulato: compra al close di t, vendi al close di t+1,
costo 4 bps per giro. Moduli nuovi: `signal_engine/ml_filter/giornaliero.py`,
`scripts/valuta_giornaliero.py`, report `reports/giornaliero_rf.json`.

### 22.2 Le feature (23)

- momentum: `ret_1d`, `ret_5d`, `ret_20d`, `ret_60d` (1-4 settimane: l'evidenza piu' solida)
- volatilita': `vol_5`, `vol_20`, `vol_ratio`
- trend: `dist_sma20`, `dist_sma50`, `dist_sma200`, `rsi_14`, `adx_14`, `bb_pos`
- candela: `range_rel`, `chiusura_rel`
- volume: `volume_rel`, `ha_volume` (sp500 e n225 non hanno volume: 0 = assente, non -1)
- macro FRED **point-in-time**: `vix`, `vix_chg_5`, `pendenza_10_2`, `dgs10_chg_20`,
  `fedfunds`, `cpi_yoy`, `unrate` — entrano solo se pubblicati **prima** della seduta
  (`data_pubb`; dove manca si usa il ritardo mediano della serie piu' 5 giorni per le
  mensili). Le sedute scoperte si scartano: niente zeri al posto del dato.

### 22.3 Dati e partizioni

| | Righe | Dal | Al |
|---|---:|---|---|
| dataset | 156.803 | 1990-01-11 | 2026-12-15 |
| train | 138.088 | 1990-01-11 | 2022-12-29 (embargo) |
| validation | 18.696 | 2023-01-02 | 2026-12-15 |

33 anni di train, 4 anni di validazione mai visti. Parametri: 300 alberi, profondita' 8,
foglia 200, `max_features=sqrt`, soglia 0,55, costo 4 bps.

### 22.4 Numeri

| | Train | Validation |
|---|---:|---:|
| righe | 138.088 | 18.696 |
| base (domani sale) | 52,1% | 53,5% |
| predice «sale» | 5,8% | 2,3% |
| accuratezza | 50,6% | 47,0% |
| AUC | 0,613 | **0,515** |
| segnali | 8.032 | **433** |
| E lordo [bps] | 63,6 | 46,4 |
| **E netto [bps]** | 59,6 | **42,4** |
| vincenti | 72,0% | 59,6% |
| profit factor | 2,69 | 1,69 |
| somma netta [bps] | 478.633 | 18.339 |
| comprare sempre: E netto | −0,5 | 2,2 |

Per anno (validazione): 2023 AUC 0,525 → 82,3 bps (34 segnali); 2024 0,497 → 6,4 (150);
2025 0,509 → 46,2 (127); 2026 0,527 → 71,4 (122). Tutti e quattro positivi.
Nessun segnale con salto di calendario > 4 giorni (0 su 433): i risultati non sono ponti.
Migliori: kospi +248,7 (18), nasdaq100 +105,6 (36), natural-gas +77,8 (14), hsi +62,3 (12);
peggiori: silver −50,6 (23), gold −24,0 (18), copper −19,7 (22).
Feature piu' usate (dal train): `vix_chg_5` 0,079, `vix` 0,064, `fedfunds` 0,063,
`pendenza_10_2` 0,062, `cpi_yoy` 0,061, `dgs10_chg_20` 0,060.

### 22.5 Robustezza

- 3 semi diversi: E netto 42,4 / 34,1 / 34,0 bps con 433 / 406 / 438 segnali.
- **Etichette mescolate dentro ogni strumento** (stesso tasso base, niente serialita'):
  il modello da' 1 segnale a soglia 0,55 (contro 433 veri) e AUC 0,511. La coda alta
  non nasce dal caso.
- Tolti nasdaq100, kospi, n225: 348 segnali, E 24,3 bps (regge, cala).
- Tolti i 10 migliori segnali su 433: E 19,9 bps; tolti i 20: 8,6 bps.
  **I primi 20 segnali fanno l'80,7% della somma**: il profitto e' concentrato in poche
  giornate di rimbalzo.
- Regola semplice di confronto: comprare dopo una giornata a −2% da' 15,8 bps su 1.154
  casi (a −1%: 10,6 bps su 3.021). Il modello fa 42,4 bps su 433 segnali, cioe' seleziona
  meglio, ma non e' un'altra cosa.
- **AUC 0,515**: sul ranking complessivo il modello non batte il caso (0,511 con etichette
  mescolate). Il vantaggio vive solo nella coda p >= 0,55.

### 22.6 Revisione indipendente

Revisione affidata a sottoagente (glm-5.3-flash), verdetto «ok con riserve», 20 rilievi.
Correzioni fatte: `volume_rel` a NaN quando il volume e' 0 (prima dava −1), `ha_volume`
esplicito; macro senza `fillna(0)` (le sedute scoperte si scartano: il dataset parte dal
1990, quando nasce il VIX); RSI, ADX e Bollinger presi da `market_data` (stesse formule
del progetto, `ddof=0`); `data_pubb` mancante = ritardo mediano della serie + 5 giorni per
le mensili; ritorno semplice al posto del logaritmo nelle metriche; `gap_giorni` e conto
a parte dei salti > 4 giorni; `ValueError` se `validation_da <= train_fino` (prima si
sovrapponevano in silenzio); `carica_barre` via `repo.giornaliere()` pubblica; cache
parquet con impronta del codice; import morti e stampa di AUC `None` sistemati; test
nuovi `tests/test_giornaliero.py` (3, tutti verdi).

### 22.7 Limiti

- Il risultato e' **sopra il caso solo nella coda**: 2,3% dei giorni, 433 segnali in 4 anni.
  L'AUC complessivo (0,515) non e' distinguibile da 0,511 delle etichette mescolate.
- L'80% della somma viene da 20 segnali: serve un anno in piu' di validazione o un
  campione fuori dal 2023-2026 per dire se la coda tiene.
- Il modello, come mostra l'importanza, guarda prima al macro (VIX, tassi, inflazione) e
  poi al trend (`dist_sma200`, `ret_1d`): e' un modello di «rimbalzo dopo la paura»,
  non un momentum classico.

### 22.8 Riproducibilita'

```bash
cd C:/Users/matti/projects/cryptotraderjules
PY=/c/Users/matti/AppData/Local/Programs/Python/Python311/python.exe
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/valuta_giornaliero.py --train-fino 2022-12-31 --validation-da 2023-01-01
env -u PYTHONPATH -u VIRTUAL_ENV $PY -m pytest tests/test_giornaliero.py -q
#   -> reports/giornaliero_rf.json, data/market/giornaliero/dataset.parquet
```

## 23. Tabella di riepilogo del test giornaliero (20 slot) — e un difetto di disegno

### 23.1 La forma nuova

Il 19/12 Mattia ha fissato la forma della tabella di riepilogo dei test: una tabella per
set (Train, Test), righe = mesi, colonne **Righe · Segnali · Filtrati dal modello · % successo
· Accuratezza · Capitale Δ%**, riga Totale in fondo. La vecchia «tabella canonica» a quattro
colonne e' stata cancellata da `references/filtro-random-forest.md` (skill
cryptotraderjules-progetto) e sostituita dalla regola nuova. Script:
`scripts/tabella_riepilogo_giornaliero.py`, uscita `reports/tabella_riepilogo_giornaliero.json`
(48 mesi di test + 396 di train).

### 23.2 I numeri (soglia 0,55 · costo 4 bps · 20 acquisti paralleli)

| Set | Righe | Segnali | Filtrati | % successo | Accuratezza | Capitale Δ% |
|---|---:|---:|---:|---:|---:|---:|
| Train 1990-2022 (396 mesi) | 138.088 | 138.088 | 8.032 | 72,0% | 50,6% | +979% |
| Test 2023-2026 (48 mesi) | 18.696 | 18.696 | 433 | 59,6% | 47,0% | **+9,5%** |

Test da 100 € a 109,46 € in ~4 anni. 11 mesi su 48 in perdita; peggiore 2024-10 (−0,9%),
migliore 2024-08 (+1,5%); 8 mesi su 48 senza alcun segnale filtrato. Ogni slot = capitale/20,
una posizione dura un giorno, quindi il limite 20 non morde mai (al massimo 19 strumenti
nella stessa data).

### 23.3 Il difetto: righe = segnali

Nella giornaliera **non c'e' una regola d'ingresso**: il modello decide su ogni barra e il
trade parte a p >= 0,55. Per questo «segnali» coincide con «righe» (colonna inutile). Nel bot
a minuti il segnale nasce dalla strategia (`EMACrossoverStrategy`, `strategy.py` 117-157:
BUY quando EMA 8 incrocia al rialzo EMA 21, separazione >= 3 bps) e il Random Forest e' solo
filtro. Con quella stessa regola sulle candele giornaliere:

| Set | Righe | Incroci BUY (EMA 8/21) | Quota |
|---|---:|---:|---:|
| Train | 138.107 | 2.674 | 1,9% |
| Test | 18.696 | 390 | 2,1% |

390 segnali in 4 anni = 8 al mese: il filtro va riaddestrato sui soli incroci (non su tutte
le righe) e la soglia ricalibrata. Scelte aperte, in attesa di Mattia: (1) incrocio EMA 8/21
come nel bot, (2) media diversa (es. SMA 50/200), (3) modello «puro» senza incrocio.

### 23.4 Riproducibilita'

```bash
env -u PYTHONPATH -u VIRTUAL_ENV $PY scripts/tabella_riepilogo_giornaliero.py --usa-cache
#   -> reports/tabella_riepilogo_giornaliero.json
```

