# Trasparenza, Stato Attuale e Limiti Noti

## 1. Analisi di Redditività dell'incrocio EMA (`EMACrossoverStrategy`)

> **Stato attuale (dicembre 2026)**: la classe `EMACrossoverStrategy` non viene piu' istanziata
> dal motore dal vivo. Le sue medie (8/21 per la corsia A, 5/13 per la B) sono solo il **filtro
> di direzione** delle corsie `MomentumBurstStrategy`, che con `Breakout1m` e' l'ingresso vero
> (`docs/02-logica-di-trading.md` §2). L'analisi che segue resta la misura storica
> dell'incrocio usato come strategia a se'.

L'analisi quantitativa condotta su un campione esteso di **30,000 candele REALI 1m di mercato (~21 giorni continuativi)** ha dimostrato in modo statisticamente inconfutabile l'assenza di redditività costante per la strategia `EMACrossoverStrategy` nella configurazione attuale:

### Risultati Numerici Definitivi su Dati Reali (30,000 Barre 1m):
* **Expectancy Media Netta ($\mu$)**: **$+1.63\text{ bps / trade}$** (con 50,000 CRO stake / 0% Maker fee).
* **Errore Standard ($\text{SE}$)**: **$4.76\text{ bps}$**.
* **Intervallo di Confidenza al 95%**: **$[-7.69\text{ bps}, +10.95\text{ bps}]$**.
* **Significatività Statistica ($p < 0.05$)**: **NO**. L'intervallo include ampiamente lo zero e valori negativi.

### Incoerenza Walk-Forward sulle 3 Finestre Settimanali:
* **Settimana 1 (12–19 Luglio)**: Expectancy $+3.28$ bps ($PF = 1.13$).
* **Settimana 2 (19–25 Luglio)**: Expectancy **-6.03 bps** ($PF = 0.78$) $\rightarrow$ **Perdita netta marcata**.
* **Settimana 3 (25 Lug–01 Agosto)**: Expectancy $+7.88$ bps ($PF = 1.37$).

**Conclusione Strategica**: La strategia oscilla tra guadagni e perdite marcate a seconda che il mercato sia in trend o in sideways/chop. Senza un filtro di regime di trend capace di disattivare il trading nelle fasi di consolidamento, l'expectancy non è distinguibile dal rumore campionario.

---

## 2. Perché il Gate Live è Bloccato e Requisiti per lo Sblocco

Il gate `NotImplementedError` in `order_executor/live_engine.py` e `order_executor/cryptocom_rest.py` **RESTA BLOCCATO**.

### Cosa Manca per l'Eventuale Sblocco:
1. **Decisione sulla Strategia**: Modifica ed introduzione di un filtro di regime di trend per evitare i periodi di chop o scelta di una strategia alternativa con edge dimostrato. Oggi esistono il filtro di direzione EMA (>= 3 bps) e i filtri di mercato (spread, ATR%, volume, chop) davanti a `MomentumBurstStrategy`, ma l'edge resta da dimostrare.
2. **WebSocket Privato (Livello 1)**: Implementazione del feed WebSocket privato per la ricezione istantanea dei fill dagli user data stream di Crypto.com, affiancando il loop di riconciliazione REST a 15s (Livello 2).
3. **Approvazione Esplicita dell'Utente**: Convalida finale manuale prima di qualsiasi chiamata reale in Testnet o produzione.

---

## 3. Bug Noti e Correzioni Architetturali Recenti

* **Dashboard Login & Status Offline Resolution**: Risolto l'inghippo di autenticazione per cui la Dashboard visualizzava *"Login fallito: la password nel build non coincide con ADMIN_PASSWORD nel .env"* e *"System Offline"*. Il problema era causato dall'embedding a tempo di compilazione Vite (`VITE_ADMIN_PASSWORD`) nella build statica JS Nginx rispetto alla sovrascrittura di default a runtime in `_resolve_security_config()`. La correzione ha rimosso la sovrascrittura trasparentemente a runtime ed ha introdotto la resilienza di login lato sia backend che frontend React.
* **Free Available Balance Sizing**: Risolto il bug per cui il risk manager calcolava l'esposizione notionale sulla base del capitale teorico senza considerare i fondi già impegnati su altre posizioni aperte (`max_open_positions: 2`), prevenendo rifiuti per `INSUFFICIENT_FUNDS`.
* **Orphan Order Cleanup**: Aggiunto un ciclo di retry con alert critico su `system:alerts` (`ORPHAN_ORDER_CLEANUP_FAILED`) per garantire che la cancellazione dell'ordine TP/SL opposto non fallisca se l'exchange non risponde.
* **Opposite Order Resizing**: Implementato il ridimensionamento automatico dell'ordine condizionale opposto in caso di esecuzione parziale (`PARTIALLY_FILLED`).
* **Fix `bar_to_ticks()`**: Corretto il calcolo dei tick dinamici all'interno delle candele nei backtest, ancorando il bid/ask al prezzo corrente del tick anziché al close fisso della barra.

---

## 4. Strategie Mantenute vs Rimosse nella Fase A

### 🟢 Strategie MANTENUTE (non rimosse dal codice):
* **`MomentumBurstStrategy`**: **ATTIVA** (corsie A e B), motore dell'ingresso dal vivo insieme a
  `Breakout1m` (rottura della candela da 1 minuto): vedi `docs/02-logica-di-trading.md` §2.
* **`EMACrossoverStrategy`**: **ATTIVA in `config.yaml` solo come fornitrice dei periodi EMA**
  (8/21 per A, 5/13 per B) al filtro di direzione delle corsie MomentumBurst; la classe non
  viene istanziata dal motore.
* **`OrderBookImbalanceStrategy`**: **MANTENUTA** (disattivata in `config.yaml`). Non è stata cancellata perché richiede un feed di profondità d'ordine L2/L3 in tempo reale; i test condotti su sole candele 1m non sono quantitativamente attendibili.
* **`MicroStructureBreakoutStrategy`**: **MANTENUTA** (disattivata in `config.yaml`). Non è stata cancellata perché richiede il nastro dei singoli tick L3; le barre 1m non consentono un test accurato della microstruttura.

### 🔴 Strategie RIMOSSE per assenza di edge:
1. **`VWAPDeviationStrategy`**: Rimosso ($PF = 0.42$). Generava finti segnali contrarian nelle fasi di trend prolungato.
2. **`VolatilityExpansionStrategy` (Varianti A e B)**: Rimosso ($PF = 0.31$). Incorreva in un fee drag insostenibile entrando a fine movimento.
3. **`BollingerMeanReversionStrategy`**: Rimosso ($PF = 0.48$). Operava contro l'inerzia dei micro-trend reali.
4. **`llm_optimizer/legacy_apply.py`**: Modulo legacy di riscrittura a runtime del file `config.yaml`, rimosso e sostituito da `advisor.py` (read-only).

---

## 5. Filtro Random Forest per regime di mercato (`signal_engine/ml_filter`) — dicembre 2026

Filtro opzionale sul segnale **BUY**: quattro `RandomForestClassifier`, uno per regime di
mercato, addestrati ciascuno su un mese del primo set (2025-09, 2026-02, 2026-08, 2026-11) x 17
coppie, candele 60m (~12.000 righe per modello). Feature: distanza del prezzo dalla EMA corta (5)
e lunga (13) in bps, separazione con segno, tendenza, pendenza delle EMA; etichetta: direzione
del prezzo nell'ora successiva. Il BUY viene scartato se il modello del regime da' P(rialzo) < 0,5.

* **Isolamento dei set**: il secondo set (validazione: 2025-07, 2024-04, 2023-10, 2022-06) non e'
  raggiungibile dall'addestramento: `regimes.py` ha risolutori separati che rifiutano i mesi
  dell'altro set e `training_dataset(regime)` non accetta un mese come parametro.
* **Tenuta interna** (ultimo 30% delle ore di ogni coppia dello stesso mese): accuratezza
  49,9-53,1%, AUC 0,50-0,54 — al limite del caso.
* **Test sulla strategia B-60m sep30** (17 coppie, fee 0,10%/lato + 2 bps slip):
  * primo set, con addestramento: 107 → 51 trade, E +18,85 → **+30,15 bps**, somma +2017 → +1538 bps
    (63 BUY scartati su 95);
  * secondo set, sola inferenza: 213 → 133 trade, E −9,88 → **−59,78 bps**, somma −2103 → −7951 bps
    (87 BUY scartati su 173).
* **Verdetto**: il filtro migliora il risultato in campione e lo peggiora fuori campione.
  **Non confermato**: in `config.yaml` `ml_filter.enabled: false`, regime da scegliere a mano.
  Dettagli e numeri per mese: `reports/EVAL_STORY_2026-12.md` §11.
* **Varianti provate dopo, tutte non confermate** (dettagli in `reports/EVAL_STORY_2026-12.md`
  §16-20; nulla attivo nel bot):
  * modello unico sulla crescita della volatilita' (§17) e «tabella proposta» con 40 colonne e
    4 regimi (§16);
  * **bias di escursione** su 36 colonne senza `regime_*`: `bias = (salita − discesa)/(salita +
    discesa)` sulla finestra futura, tre casi (`caso2` > 1/3, `caso3` > 1/2, `specchio` < −1/3),
    embargo di 72 ore fra addestramento e prova (§18-19). A 1 ora: validazione AUC 0,507,
    capitale a 20 posizioni −0,80% contro −0,29% base. A **3 giorni (72 ore)**: validazione AUC
    0,540, capitale −1,78% contro −0,29%. Con **regolarizzazione forte e passo 72 ore** (527
    righe): in campione AUC 0,587 (era 0,905), validazione AUC **0,441** (sotto il caso),
    capitale −3,15% contro −0,29%.
  * La lettura: in campione c'era (0,905) ma era **memoria**; toglierla fa sparire il segnale.
    Con 527 righe la prova ha poca potenza (per AUC 0,55 servono ~1.000 righe, per 0,52 ~6.000).
    Per riaprire la domanda: 24-36 mesi di dati (le 17 coppie sono correlate: rho = 0,71).

