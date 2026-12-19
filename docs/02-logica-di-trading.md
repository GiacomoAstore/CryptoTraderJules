# Logica di Trading e Gestione del Rischio

## 0. Filtro Random Forest sul segnale di acquisto (opzionale, `ml_filter`)

Prima del consenso, il `signal_engine` puo' applicare un filtro Random Forest addestrato per
regime di mercato (`signal_engine/ml_filter/`).  Feature calcolate sui **close delle candele
60m** appena chiuse: distanza del prezzo dalla EMA corta (5) e dalla EMA lunga (13) in bps,
separazione con segno fra le due, `trend` (1 se EMA corta > EMA lunga), pendenza delle due EMA.
Il modello prevede la **direzione della prossima ora** (close fra un'ora > close attuale).

```text
tick ──► CloseSeries (chiude un'ora al primo tick del bucket nuovo)
           │  close delle ultime 240 ore
           ▼
   segnale BUY ──► RandomForestPredictor.decide(regime, "BUY", feature, soglia 0,5)
           │            p(rialzo) >= 0,5 -> passa
           │            p(rialzo) <  0,5 -> VETO (nessun ordine)
     segnale SELL ──► passa sempre
   senza regime / senza storia (< 13 ore) ──► astensione: passa
```

* **Quattro modelli, uno per regime**: `laterale_calmo` (addestrato su 2025-09), `alta_volatilita`
  (2026-02), `rialzo_pulito` (2026-08), `ribasso_violento` (2026-11).  Il regime si imposta a mano
  in `config.yaml` (`ml_filter.regime`); la scelta automatica non esiste ancora.
* **Config**: `ml_filter: {enabled: false, regime: "", threshold: 0.5}` — oggi disattivato perche'
  il test di validazione non ha confermato il filtro (`reports/EVAL_STORY_2026-12.md` §11).
* **Varianti sperimentali, tutte non confermate** (solo studio, non collegate al bot):
  * «tabella proposta», 4 modelli per regime su 40 colonne multi-orizzonte (§16);
  * modello unico sulla **crescita della volatilita'** (§17);
  * **bias di escursione** su 36 colonne senza regime: `bias = (salita − discesa)/(salita +
    discesa)` sulla finestra futura, tre casi (`caso2` > 1/3, `caso3` > 1/2, `specchio` < −1/3),
    orizzonte a 1 ora (§18) e a 3 giorni / 72 ore (§19), con prova di regolarizzazione e
    finestre non sovrapposte (§20). Esiti: validazione AUC 0,507 (1 ora), 0,540 (3 giorni),
    0,441 (regolarizzato): in campione c'era (0,905) ma era memoria. Fuori campione il filtro
    non migliora il risultato in nessuna delle forme provate.

## 1. Ciclo di Vita Completo di un Trade

Due strade separate producono segnali: le **corsie MomentumBurst + filtro EMA** (A e B) e la
**rottura della candela da 1 minuto** (`Breakout1m`).  Entrambe partono solo con
`bot:status = running` in Redis.

```text
[ Data Ingestion ] tick normalizzato su ticks:BTCUSDT
        │
        ▼
[ Signal Engine ]  (ogni tick; cancello: bot running, poi 500 ms dall'ultimo segnale)
        │
        ├─(a) candela 1m del simbolo: si aggiorna a ogni tick; al primo tick del minuto
        │      nuovo si chiude la precedente ──► Breakout1m
        │      (close oltre max/min delle 20 candele precedenti e volume > media 20)
        │      ──► segnale diretto su signals:BTCUSDT, senza filtri di mercato,
        │          senza filtro EMA, senza tetto orario
        │
        └─(b) corsie A e B: MomentumBurst (ATR x 1,25 / 1,50 su finestra 3,5 s / 2,5 s,
               volume minimo 0,15 / 0,25, spread 10 / 8 bps)
               ──► filtri di mercato (spread, ATR%, volume, chop, margine vs fee)
               ──► filtro di direzione EMA (8/21 per A, 5/13 per B, separazione >= 3 bps)
               ──► [filtro Random Forest, oggi spento]
               ──► tetto 15 segnali/ora/simbolo ──► signals:BTCUSDT (vince la prima corsia)
        │
        ▼
[ Risk Manager ]  circuit breaker chiuso · max 2 posizioni (aperte + in attesa)
        │  ATR da candele 5m >= 8 bps
        │  esposizione = min(rischio 0,8% / distanza SL x prezzo, 500 USDT, saldo libero)
        │  profitto atteso >= 2x commissioni
        │  ordine LIMITE: prezzo segnale -13 bps (BUY) / +13 bps (SELL)
        │  SL = limite - 1,8 ATR · TP = limite + 2,0 ATR
        │  Ordine approvato su approved_orders:BTCUSDT
        ▼
[ Order Executor ]  (PAPER_TRADING=true: saldi finti A e B da 500 USDT)
        │  attesa: si riempie se prezzo <= limite (BUY) o >= limite (SELL),
        │          altrimenti TIMEOUT dopo 300 s
        │  posizione aperta: SL 1,8 ATR, TP 2,0 ATR, stop a pareggio a +1 ATR,
        │                    trailing a 0,9 ATR dal massimo/minimo
        ├─► prezzo <= SL (BUY) o >= SL (SELL) ──► SL_HIT
        ├─► prezzo >= TP (BUY) o <= TP (SELL) ──► TP_HIT
        └─► dopo 300 s dall'apertura ──► TIMEOUT (chiusura al prezzo corrente)
```

> In `config.yaml` la voce `EMACrossoverStrategy` e' `enabled: true`, ma la classe
> `EMACrossoverStrategy` **non viene istanziata** dal motore: da quella voce si leggono solo
> `fast_period` e `slow_period`, usati come filtro di direzione.  A fare scattare l'ingresso e'
> `MomentumBurstStrategy` (corsie A e B) o `Breakout1m`.

---

## 2. Cosa Fa Scattare un Segnale

### 2.1 Corsie `MomentumBurstStrategy` + filtro di direzione EMA (varianti A e B)

Parametri letti da `config.yaml` (`strategies: MomentumBurstStrategy`; EMA da
`EMACrossoverStrategy`):

| Parametro | **Corsia A** | **Corsia B** | Note |
| :--- | :--- | :--- | :--- |
| **EMA veloce / lenta** | **EMA 8 / 21** | **EMA 5 / 13** | aggiornate a ogni tick sul prezzo |
| **Separazione minima EMA** | **3 bps** | **3 bps** | unico valore `signal_engine.ema_min_separation_bps` |
| **Soglia movimento (`atr_mult`)** | **1,25 x ATR** | **1,5 x ATR** | ATR su 14 tick |
| **Finestra (`window_ms`)** | **3.500 ms** | **2.500 ms** | variazione prezzo e volume nella finestra |
| **Volume minimo finestra (`min_volume`)** | **0,15** | **0,25** | somma quantita' scambiate |
| **Spread massimo (`max_spread_bps`)** | **10 bps** | **8 bps** | spread bid/ask al momento del tick |

Campi presenti in config ma **non usati** dal percorso del segnale dal vivo:
`min_separation_bps` di `variant_b` (5), `min_book_qty`, `weight`.

Sequenza deterministica, per ogni tick e per ogni corsia:

1. bot acceso (`bot:status = running`) e strategia non disattivata (`phase1:disable:MomentumBurstStrategy`);
2. spread bid/ask <= 10 bps (A) / 8 bps (B);
3. volume scambiato negli ultimi 3.500 ms (A) / 2.500 ms (B) >= 0,15 / 0,25;
4. variazione % del prezzo nella stessa finestra, in valore assoluto, **maggiore** di
   `(ATR / prezzo) x atr_mult`, e l'ultimo tick spinge nello stesso verso
   (`side = BUY` per comprare, `side = SELL` per vendere);
5. **filtri di mercato** sullo snapshot degli ultimi 100 tick (`market_filters.py`):
   spread <= 10 bps · ATR% fra 0,00004 e 0,022 · volume ultimi 3.000 ms >= 0,05 ·
   `chop_ratio` (finestra 30) <= 5,5 · margine atteso >= 40 bps;
6. **filtro di direzione EMA**: `|EMA veloce - EMA lenta| / prezzo x 10000 >= 3 bps` e
   allineamento col verso (BUY solo con veloce > lenta, SELL solo con veloce < lenta);
7. filtro Random Forest sul BUY (oggi spento);
8. tetto **15 segnali/ora/simbolo** e attesa minima **500 ms** dall'ultimo segnale del simbolo;
   nel ciclo la corsia A viene esaminata prima della B: quando una corsia emette, l'altra
   viene saltata per quel tick.

Nota: al punto 5 il «margine atteso» non scende mai sotto 40 bps, perche' la strategia lo
forza a un minimo di 40 (`_edge_bps`): quel controllo e' sempre soddisfatto e non filtra nulla.

### 2.2 Rottura della candela da 1 minuto (`Breakout1m`)

* Una candela per simbolo, tenuta in memoria e in Redis (`signal_engine:1m_candle:<simbolo>`).
* Si chiude al primo tick del minuto successivo (`process_tick` in `breakout_1m.py`).
* Storico: ultime **20 candele** chiuse.
* Condizioni per il segnale, sulla candela appena chiusa:
  * volume della candela **maggiore** della media dei volumi delle 20 candele precedenti;
  * chiusura **sopra** il massimo (o **sotto** il minimo) delle 20 candele precedenti
    (margine `breakout_buffer_bps` = 0).
* Pubblicazione immediata su `signals:<simbolo>` con `strategy_name = "Breakout1m"`,
  `ab_variant = "A"`, prezzo = chiusura della candela.
* **Non** passano da `passes_market_filters`, ne' dal filtro EMA, ne' dal filtro Random Forest,
  ne' dal tetto orario; resta valido il solo cancello del bot acceso e dei 500 ms.
* Ogni candela chiusa viene anche accodata al `CandleWriter` (MySQL
  `FINANCE.ASSET_VALORI_MINUTO`, `fonte = cryptocom_live`).

---

## 3. Gestione del Rischio e Position Sizing

Valori in `config.yaml` → `risk`:

| Voce | Valore |
| :--- | :--- |
| `max_open_positions` | **2** (contano insieme posizioni aperte e ordini in attesa) |
| `max_exposure_per_symbol_usdt` | **500** |
| `max_daily_loss_usdt` | **40** |
| `max_consecutive_losses` / pausa | **3** / **45 min** |
| `risk_per_trade_pct` | **0,8%** del saldo |
| `stop_loss_atr_multiplier` | **1,8** |
| `take_profit_atr_multiplier` | **2,0** |
| `min_profit_multiplier_vs_fees` | **2,0** |
| `commission_rate` | **0,075%** per lato |
| `entry_pullback_bps` | **13 bps** |
| `min_atr_bps` | **8 bps** |

### A) Circuit Breaker
* **Perdita Massima Giornaliera**: Cappata a **$40.00 USDT**. Al raggiungimento della soglia, il bot arresta qualsiasi nuova apertura per la giornata.
* **Consecutive Losses Pause**: Dopo **3 perdite consecutive**, il sistema imposta lo stato `status: open` nell'hash Redis `risk:circuit_breaker` ed attiva la pausa operativa inviando una notifica sul canale `phase1:urgent`.

### B) Controlli prima di approvare un segnale
1. bot acceso; circuit breaker chiuso;
2. al massimo **2** elementi fra posizioni aperte e ordini in attesa; nessuna posizione e
   nessun ordine in attesa gia' presenti per la stessa coppia (simbolo + corsia);
3. **ATR** preso dalle candele da 5 minuti (cache del risk manager); se assente si usa il
   valore minimo `min_atr_bps = 8`; sotto 8 bps il segnale viene rifiutato (`Low Volatility`);
4. esposizione e quantita' (punto C);
5. profitto atteso lordo >= **2x** commissioni di andata e ritorno (`Low Profitability`).

### C) Position Sizing con *Free Available Balance* Netto
Il dimensionamento della posizione si basa sulla formula del rischio percentuale fisso ($0.8\%$ per trade) sul capitale disponibile netto:

$$\text{Rischio in USD} = \text{Total Balance} \times 0.8\%$$
$$\text{Calculated Notional} = \frac{\text{Rischio in USD}}{\left(\frac{\text{SL Distance}}{P_{\text{entry}}}\right)}$$

Per evitare di inviare ordini non coperti dal saldo reale Spot (senza leva), l'esposizione notionale d'ingresso viene rigorosamente cappata al **Saldo Netto Libero Disponibile**:

$$\text{Free Available Balance} = \text{Total Balance} - \sum_{\text{pos} \in \text{OpenPositions}} (P_{\text{entry}} \times Q)$$
$$\text{Exposure}_{\text{finale}} = \min\left( \text{Calculated Notional}, \quad \text{max\_exposure\_per\_symbol\_usdt}, \quad \text{Free Available Balance} \right)$$

* **Reject `LOW_FUNDS`**: Se $\text{Exposure}_{\text{finale}} < \$1.00\text{ USDT}$ (min\_notional d'exchange), il segnale viene scartato dal `risk_manager` registrando `risk:stats:rejected_low_funds` ed inviando una notifica su `alerts:telegram` con `Reason: LOW_FUNDS`.

### D) Ordine limite su ritiro (pullback)
* Prezzo limite: `prezzo segnale - 13 bps` (BUY) oppure `+ 13 bps` (SELL).
* Stop e obiettivo sono ancorati **al prezzo limite**: SL a 1,8 ATR, TP a 2,0 ATR da li'.
* Distanza di trailing passata all'executor: 0,5 x distanza SL (cioe' 0,9 ATR).

---

## 4. Esecuzione (PAPER) e Uscite

Con `PAPER_TRADING=true` gli ordini non vanno all'exchange: li gestisce `PaperEngine` su due
saldi finti (`paper:balance:A`, `paper:balance:B`, partenza `STARTING_CAPITAL=500` USDT).

* **Ordine in attesa**: registrato in DB come `PENDING`; si riempie al primo tick con
  `prezzo <= limite` (BUY) o `prezzo >= limite` (SELL); scade con `TIMEOUT` dopo **300 s**.
  Insieme alle posizioni aperte conta nel tetto di **2** elementi.
* **Posizione aperta**: registrata in `positions:active:<simbolo>_<corsia>` e in DB.
* **Pareggio**: quando il prezzo va in guadagno di **1 x ATR** (ATR in bps salvato nell'ordine),
  lo stop si sposta a `ingresso + commissioni di andata e ritorno` (per il SELL: `ingresso - fee`).
* **Trailing**: a ogni nuovo massimo (BUY) o minimo (SELL) lo stop si porta a
  `prezzo - 0,9 ATR` (BUY) o `prezzo + 0,9 ATR` (SELL), mai peggiorando.
* **Chiusura**: `SL_HIT`, `TP_HIT` oppure `TIMEOUT` dopo **300 s** dall'apertura; il risultato
  netto (meno le commissioni, `COMMISSION_RATE` da ambiente, default 0,1% per lato) aggiorna il
  saldo finto e viene pubblicato su `executed_trades` e `order_events`.

---

## 5. Riconciliazione e Stop Loss Nativo (Livello 2)

* **Perché esiste il Livello 2**: Sugli exchange crypto REST/WebSocket, se una posizione viene chiusa direttamente via Take Profit o Stop Loss lato exchange, l'engine locale deve riconciliare immediatamente lo stato in memoria e cancellare l'ordine condizionale opposto (SL o TP).
* **Meccanismo di Protezione**:
  * **Dual SL/TP Tracking**: `live_engine.py` traccia sia l'ordine TP che lo SL condizionale per ciascuna posizione aperta.
  * **Orphan Order Cleanup**: Se il TP viene eseguito, l'engine esegue la cancellazione dello SL rimasto orfano con fino a 2 tentativi ed un allarme critico su `system:alerts` (`ORPHAN_ORDER_CLEANUP_FAILED`) se l'exchange non risponde.
  * **Opposite Order Resizing**: Se una posizione viene parzialmente eseguita (`PARTIALLY_FILLED`), l'ordine opposto viene automaticamente ridimensionato ed aggiornato per proteggere l'esatto ammontare residuo (`POSITION_UNPROTECTED_AFTER_RESIZE`).
