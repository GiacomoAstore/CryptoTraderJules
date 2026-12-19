# Architettura Tecnica e Mappatura Servizi

## 1. Mappatura dei Microservizi

### `data_ingestion`
* **Responsabilità**: Cattura ed armonizzazione dei dati di mercato in tempo reale direttamente dalle WebSocket ed API pubbliche di **Crypto.com Exchange**.
* **Entry Point**: `data_ingestion/main.py`
* **Dipendenze & Canali**: Connesso a `wss://stream.crypto.com/exchange/v1/market`, sottoscrive i canali `ticker.{symbol}`, `trade.{symbol}` e `book.{symbol}.10` (profondità 10), e pubblica su Redis `ticks:{symbol}`. Le funzioni di conversione simbolo `binance_to_cryptocom_symbol` sono puri helper per retrocompatibilità interna delle chiavi.
* **File Principali**:
  * `data_ingestion/main.py`: Connessione WebSocket e normalizzazione tick.
  * `data_ingestion/tick_writer.py`: Persistenza in batch su TimescaleDB.

### `signal_engine`
* **Responsabilità**: Generazione dei segnali di trading sulla base degli indicatori tecnici e dei filtri di mercato.
* **Entry Point**: `signal_engine/main.py`
* **Dipendenze & Canali**: Sottoscrive `ticks:{symbol}`, applica i filtri (`market_filters.py`), pubblica su `signals:{symbol}`.
* **File Principali**:
  * `signal_engine/strategy.py`: Implementazione di `MomentumBurstStrategy` (**attiva**, corsie A e B: e' il motore dell'ingresso), `EMACrossoverStrategy` (in `config.yaml` e' `enabled: true` ma la classe **non viene istanziata**: dalla voce si leggono solo `fast_period`/`slow_period` come filtro di direzione EMA), `OrderBookImbalanceStrategy` (disattivata), `MicroStructureBreakoutStrategy` (disattivata).
  * `signal_engine/breakout_1m.py`: `Breakout1m` — candela da 1 minuto per simbolo, chiusa al primo tick del minuto nuovo; segnale diretto quando chiusura e volume battono le 20 candele precedenti, senza filtri di mercato/EMA/tetto orario.  Flusso completo e parametri: `docs/02-logica-di-trading.md` §1-§2.
  * `signal_engine/main.py`: ciclo sui tick — cancelli (bot `running`, 500 ms dall'ultimo segnale), poi `Breakout1m.process_tick`, poi corsie `MomentumBurstStrategy` (A prima di B) con filtri di mercato, filtro EMA, filtro Random Forest, tetto 15 segnali/ora.
  * `signal_engine/market_filters.py`: Filtri di spread massimo, atr minimo e chop ratio.
  * `signal_engine/indicators.py`: Calcolo vettoriale di EMA, ATR, RSI, ChOP.
  * `signal_engine/ml_filter/`: filtro Random Forest sul segnale BUY, un modello per regime di mercato (dettagli in §1.1).
  * `signal_engine/candle_writer.py`: `CandleWriter` — coda e scrittura in parallelo delle candele 1m chiuse dal motore in MySQL (`FINANCE.ASSET_VALORI_MINUTO`), oltre che su Redis.
  * `signal_engine/market_data.py`: `MarketDataRepository` — lettura di candele e indicatori dal database `finance_mysql`.

### 1.1 `signal_engine/ml_filter` — filtro Random Forest sul BUY

Modulo Python del servizio `signal_engine`, attivo solo se `ml_filter.enabled: true` e
`ml_filter.regime` e' una delle quattro chiavi di regime in `config.yaml`; oggi in config e'
**disattivato** (nessuna forma provata del filtro e' stata confermata in validazione, vedi
`reports/EVAL_STORY_2026-12.md` §11 e §16-20). Dipendenze aggiunte a `signal_engine/requirements.txt`:
`numpy`, `scikit-learn`.

| File | Responsabilita' |
| --- | --- |
| `features.py` | feature dalle candele 60m: `ema_fast_bps`, `ema_slow_bps`, `sep_bps`, `trend`, `ema_fast_slope_bps`, `ema_slow_slope_bps` (EMA 5/13 sul close orario, nessun dato futuro) |
| `regimes.py` | i 4 regimi e la mappa mese → regime: `TRAIN_MONTHS` (primo set) e `VALIDATION_MONTHS` (secondo set), con risolutori separati che rifiutano i mesi dell'altro set |
| `dataset.py` | set di addestramento: `training_dataset(regime)` legge SOLO il mese di addestramento del regime (17 coppie, 1m → 60m, etichetta = rialzo dell'ora successiva) |
| `trainer.py` | `RandomForestTrainer`: addestra e salva un `RandomForestClassifier` per regime (300 alberi, profondita' 6, `min_samples_leaf` 100), con tenuta interna cronologica (ultimo 30% delle ore per coppia) |
| `model_store.py` | `ModelStore`: `<regime>.joblib` + `<regime>.json` (metadati, versione sklearn) in `ml_filter/models/` |
| `predictor.py` | `RandomForestPredictor`: sola inferenza. `decide()` lascia sempre passare i SELL, ferma il BUY se P(rialzo prossima ora) < soglia (0.5), si astiene senza regime o senza storia |
| `live.py` | `CloseSeries` (close orarie dal flusso di tick), `LiveMLFilter` (per `main.py`: `observe()` a ogni tick, `veto()` sul BUY), `MLFilteredStrategy` (decoratore di strategia per i test offline, con close orarie vere via `bar_closes`) |
| `proposta.py` | variante "tabella proposta" (§16): 40 feature multi-orizzonte (9 funzioni x 1h/4h/1d/3d + 4 uno-a-uno di regime), `PropostaPredictor` (chiave `proposta_<regime>`), `PropostaFilteredStrategy` |
| `dataset_proposta.py` | set dal DB `finance_mysql` (`MarketDataRepository.caratteristiche_proposta`), un mese per regime, etichetta = rialzo dell'ora successiva; `_simboli_con_giornaliere` sceglie le coppie con storia giornaliera |
| `trainer_proposta.py` | `PropostaTrainer`: un `RandomForestClassifier` per regime sulle 40 colonne, holdout cronologico 70/30 per coppia-mese |
| `volatilita.py` | variante "modello unico su crescita della volatilita'" (§17): `MODEL_KEY = volatilita_single`, `VolatilitaPredictor.decide()` (BUY solo se P(crescita) >= soglia, SELL sempre), `VolatilitaFilteredStrategy` |
| `dataset_volatilita.py` | righe della tabella proposta + etichetta propria: `vol_finestra` = std dei 60 rendimenti logaritmici al minuto in 60m; 1 se la finestra `ts+60m → ts+120m` supera quella precedente, righe senza tutti i 61 close scartate |
| `trainer_volatilita.py` | `VolatilitaTrainer`: un solo modello (tutti i 4 mesi di addestramento), holdout cronologico 70/30 per coppia-mese |
| `dataset_escursione.py` | variante "bias di escursione" (§18-20): `bias_escursione(P, M, m)` = (salita − discesa)/(salita + discesa) con salita = P − m e discesa = M − P sulla finestra di `ORE_ORIZZONTE` ore (oggi 72 = 3 giorni); 36 colonne della tabella proposta senza `regime_*`; `etichette_da_bias` → tre casi `caso2` (bias > 1/3), `caso3` (> 1/2), `specchio` (< −1/3); `mese()`, `training_dataset_escursione(..., passo_ore)` |
| `escursione.py` | `EscursionePredictor` (chiave `escursione3g_<caso>`: `prob()`, `decide()`, SELL sempre libero), `EscursioneFilteredStrategy`, descrizioni di etichette e soglie |
| `trainer_escursione.py` | `EscursioneTrainer`: un modello per caso, holdout cronologico 70/30 per coppia-mese con embargo di `embargo_ore` (default = orizzonte), `passo_ore` per campionare una riga ogni N ore, `max_features` e `min_samples_leaf` configurabili |

Addestramento: `python scripts/train_rf_filter.py` (legge solo il primo set, un mese per regime);
`scripts/train_rf_proposta.py` e `scripts/train_rf_volatilita.py` (stessi 4 mesi, dati dal DB);
`scripts/train_rf_escursione.py` (`--cases caso2|caso3|specchio`, `--depth`, `--leaf`,
`--max-features`, `--step-hours`, `--models-dir`).
Test con e senza filtro: `scripts/eval_rf_filter.py`, `scripts/eval_rf_proposta.py`,
`scripts/eval_rf_volatilita.py`, `scripts/eval_rf_escursione.py` (`--caso`, `--split
train|validation`, `--portfolio`, `--limits` per il rendimento su capitale);
`scripts/portfolio_escursione.py` e `scripts/sweep_soglia_escursione.py` per portafoglio e
soglie. Esiti: `reports/EVAL_STORY_2026-12.md` §11 (regime), §12 (unico direzione),
§16 (proposta), §17 (volatilita'), §18 (escursione a 1 ora), §19 (escursione a 3 giorni),
§20 (regolarizzazione + passo 72 ore). Nessuna di queste forme e' attiva nel bot: solo
sperimentazione, e nessuna confermata in validazione.

### `risk_manager`
* **Responsabilità**: Validazione del rischio, Circuit Breaker (perdita max giornaliera e 3 perdite consecutive), Position Sizing e cap sul *Free Available Balance*.
* **Entry Point**: `risk_manager/main.py`
* **Dipendenze & Canali**: Sottoscrive `signals:{symbol}`, pubblica su `approved_orders`, `alerts:telegram` e `phase1:urgent`.
* **File Principali**:
  * `risk_manager/main.py`: Logica del circuit breaker (`trigger_circuit_breaker`), `get_free_available_balance()`, `LOW_FUNDS` rejection check.

### `order_executor`
* **Responsabilità**: Esecuzione degli ordini in modalità Paper Trading (`PaperEngine`) e Live (`LiveEngine`), riconciliazione periodica a 15s (Livello 2), e rimozione degli ordini orfani.
* **Entry Point**: `order_executor/main.py`
* **Dipendenze & Canali**: Sottoscrive `approved_orders`, legge/scrive `positions:active:*`, pubblica su `executed_trades`, `order_events` e `system:alerts`.
* **File Principali**:
  * `order_executor/main.py`: Dispatcher principale ed engine di simulazione Paper Trading.
  * `order_executor/live_engine.py`: Engine live reale con reconciliation loop a 15s, dual SL/TP tracking e gate `NotImplementedError`.
  * `order_executor/cryptocom_rest.py`: Client REST con autenticazione HMAC SHA256 di Crypto.com (`private/user-balance`).
  * `order_executor/exchange_rules.py`: Validazione `min_qty` e `min_notional` (`get-instruments`).

### `api_gateway` & `dashboard`
* **Responsabilità**: Gateway REST/WebSocket FastAPI per servire la dashboard React con metriche in tempo reale.
* **Entry Point**: `api_gateway/main.py`

### `reporter` & `telegram_alerter`
* **Responsabilità**: Generazione report giornalieri e trasmissione notifiche su Telegram per esecuzioni o scarti di rischio.

### `llm_optimizer`
* **Responsabilità**: Analisi periodica advisor (read-only) delle performance di trading (`llm_optimizer/advisor.py`).

### `finance_mysql`
* **Responsabilità**: Database MySQL 8.4 del progetto finance (schema `FINANCE`): anagrafica `ASSET` (103 codici), valori giornalieri `ASSET_VALORI` (fonti `investing` e `apifred`), candele a un minuto `ASSET_VALORI_MINUTO` (circa 5,86 milioni di righe: storico crypto 1m più le candele `cryptocom_live` scritte dal motore dei segnali).
* **Dove sta**: servizio `finance_mysql` di `docker-compose.yml` (immagine `mysql:8.4`, container `finance_mysql`), porta **127.0.0.1:3399 → 3306**, dati nel volume esterno `db_finance_mysql_data`, schema di partenza in `finance_db/init/01-schema.sql` (eseguito da MySQL solo a volume vuoto).
* **Chi lo usa**: `signal_engine` (`candle_writer.py` in scrittura, `market_data.py` in lettura), gli script di analisi in `scripts/` e il Portale, con l'utente `admin` (stessa parola d'ordine del progetto finance originale) o `root`.
* **Ambiente**: `MYSQL_ROOT_PASSWORD` da `FINANCE_MYSQL_ROOT_PASSWORD`, schema da `FINANCE_MYSQL_DATABASE` (default `FINANCE`). Healthcheck con `mysqladmin ping` (intervallo 10 s, 12 tentativi).

---

## 2. Schema delle Tabelle TimescaleDB

* **`orders`**: Storico completo degli ordini inviati/ricevuti (`id`, `symbol`, `side`, `price`, `quantity`, `status`, `strategy`, `ab_variant`, `created_at`).
* **`positions`**: Tabella dello stato attivo delle posizioni aperte (`symbol`, `ab_variant`, `entry_time`, `entry_price`, `quantity`, `side`, `stop_loss`, `take_profit`).
* **`trades`**: Registro definitivo dei trade conclusi con PnL netto e fee sostenute (`id`, `symbol`, `side`, `entry_price`, `exit_price`, `quantity`, `pnl_usdt`, `pnl_bps`, `close_reason`, `close_time`).

---

## 3. Canali Redis Pub/Sub e Formato Messaggi

* **`ticks:{symbol}`**: Payload tick normalizzato (`{"symbol": "BTCUSDT", "price": "65000.0", "bid_price": "64999.5", "ask_price": "65000.5", "timestamp_ms": 1772500000000}`).
* **`signals:{symbol}`**: Segnale emesso da signal engine (`{"symbol": "BTCUSDT", "type": "BUY", "price": "65000.0", "strategy": "EMACrossoverStrategy", "ab_variant": "A"}`).
* **`approved_orders`**: Ordine approvato da RiskManager con parametri SL/TP/Sizing calcolati (`{"command_id": "...", "symbol": "BTCUSDT", "type": "BUY", "price": "65000.0", "quantity": "0.0015", "stop_loss_price": "64770.0", "take_profit_price": "65455.0"}`).
* **`executed_trades`**: Notifica di chiusura trade (`{"symbol": "BTCUSDT", "pnl_usdt": 1.25, "pnl_bps": 19.2, "close_reason": "TP"}`).
* **`system:alerts`**: Alert di errore/critici inviati da LiveEngine (`{"level": "error", "message": "Live trading not enabled — Phase 2 gate required", "symbol": "BTC_USDT"}`).
* **`phase1:urgent`**: Notifiche urgenti di apertura Circuit Breaker (`{"event": "circuit_breaker_open", "message": "Circuit breaker APERTO..."}`).
* **`alerts:telegram`**: Notifiche di scarto filtri ed allerte telegram (`{"event": "risk_filter", "message": "Reason: LOW_FUNDS..."}`).

---

## 4. Convenzioni di Naming delle Chiavi Redis

Il sistema adotta la convenzione rigida `dominio:entita:attributo`:

* **`paper:balance:A` / `paper:balance:B`**: Saldo USDT simulato in Paper Trading per la variante A e B.
* **`live:balance:usdt`**: Saldo totale USDT letto da Crypto.com via `private/user-balance`.
* **`live:balance:free_usdt`**: Saldo libero USDT disponibile letto dall'exchange.
* **`positions:active:{pos_key}`**: JSON rappresentante la posizione attiva in memoria (`{"symbol": "BTCUSDT", "ab_variant": "A", "entry_price": "65000.0", "quantity": "0.0015"}`).
* **`risk:circuit_breaker`**: Hash Redis indicante lo stato di pausa del circuit breaker (`{"status": "open", "reason": "...", "until": "..."}`).

---

## 5. Rete Docker, volumi e servizi che parlano col database finance

* Tutti i servizi stanno sulla rete `cryptoscalper_net` (nome Docker `<cartella>_cryptoscalper_net`), `finance_mysql` compreso: da `signal_engine` il DB si risolve per nome (`finance_mysql:3306`).
* Nel container `signal_engine` il DSN arriva da `FINANCE_DB_DSN_DOCKER` (`environment:` in `docker-compose.yml`); sull'host e negli script si usa `FINANCE_DB_DSN` (`127.0.0.1:3399`).
* Volumi: `timescaledb_data` e `redis_data` sono del progetto; `db_finance_mysql_data` è esterno, quindi `docker compose down -v` non cancella i dati finance.
* `signal_engine` parte dopo `redis` e `finance_mysql` (healthcheck); se il DB finance non risponde il motore parte lo stesso e `CandleWriter` riprova alla prima scrittura.
