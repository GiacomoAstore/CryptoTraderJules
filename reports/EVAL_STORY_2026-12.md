# Backtest storico — eval_story

**Progetto:** CryptoTraderJules (`C:\\Users\\matti\\projects\\cryptotraderjules`)
**Data:** 17 dicembre 2026
**Aggiornato:** 18 dicembre 2026 — aggiunta la sezione 17 (filtro Random Forest a modello unico sulla crescita della volatilita'), e prima la sezione 16 (filtro Random Forest "tabella proposta", quattro modelli per regime, feature multi-orizzonte lette dal DB), la sezione 15 (candele 1m del motore scritte anche su MySQL in parallelo a Redis), la sezione 14 (repository dal DB) e prima la sezione 12 (filtro Random Forest a modello unico, 28 caratteristiche su 4 mesi insieme) e, prima, la sezione 11 (filtro per regime, con il conto dei trade bloccati) e la sezione 10 (Punto 1: turnover, portafoglio, verifica fuori campione)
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
