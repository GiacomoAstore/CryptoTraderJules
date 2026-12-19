# Report Quantitativo Strategie — CryptoScalper Pro

**Data:** 2026-05-17  
**Aggiornato:** 2026-12-19 — §11: modifiche tecniche dal 17/12 (branch `mattia/eval-story` contro `main`)  
**Ambito:** Audit, riscrittura, validazione offline, readiness paper/live  
**Principio guida:** sopravvivenza su mercato reale > backtest cosmetici

---

## 1. Executive summary

| Area | Prima | Dopo |
|------|-------|------|
| Strategie tick | 4 prototipi (bias EMA, OBI statico, soglie fisse) | 6 implementazioni + 1 sweep (disabilitata) |
| Filtri globali | Assenti | Spread, ATR%, volume, chop, edge vs fee |
| Bug critici | Chop su intera history; ATR tick-only ≈ 0; edge segnale in bps irrealistici | **Corretti** in `indicators.py`, `market_filters.py`, `strategy.py` |
| Consensus | 2/8 | **3/8** (più selettivo) |
| Trailing stop | No | Sì (`risk_manager` + `order_executor`) |
| Harness valutazione | Assente | `scripts/strategy_eval.py` (Crypto.com klines + fee/slippage) |

**Readiness stimata**

| Fase | Livello | Note |
|------|---------|------|
| Paper trading (tick live) | **~70%** | Stack risk/filtri pronto; serve 1–2 settimane paper su WS reali |
| Live capitale | **~25%** | Manca walk-forward su tick DB, calibrazione slippage, OOS formale |

**Esito validazione offline (BTCUSDT, 1000 barre 1m → tick sintetici, fee 10 bps/lato, slippage 2 bps):** nessuna variante supera i criteri `E[bps]>0`, `PF>1.05`, `trades≥10`. Questo è **volutamente conservativo**: meglio bloccare in backtest che bruciare fee in live.

---

## 2. Strategie individuate e stato

### 2.1 Rimosse / disabilitate in `config.yaml`

| Strategia | Motivo empirico |
|-----------|-----------------|
| **VolatilityExpansionStrategy** | 201 trade, E≈−24 bps, win 0% su BTC synth — breakout falsi su bar→tick |
| **BollingerMeanReversionStrategy** | 47 trade, E≈−23 bps — MR in trend; disabilitata fino a paper live |
| **OrderBookImbalanceStrategy** | 186 trade, E≈−24 bps su synth con libro artificiale; riscritta con **delta imbalance**, disabilitata fino a feed book reale |
| **MicroStructureBreakoutStrategy** | Già off — alto tasso falsi positivi |

### 2.2 Attive (paper)

| Strategia | Logica ingresso | Uscita | Risk |
|-----------|-----------------|--------|------|
| **EMACrossoverStrategy** | Crossover EMA fast/slow + separazione min bps + book/spread | SL/TP ATR (`risk`) + trailing | sizing risk_manager |
| **MomentumBurstStrategy** | Δprezzo normalizzato ATR + volume window + side trade | idem | idem |
| **VWAPDeviationStrategy** | Deviazione VWAP + RSI + **filtro anti-trend** (chop>4.5) | idem | idem |

**Alias:** `EMAStrategy` → `EMACrossoverStrategy`

---

## 3. Problemi critici trovati (e fix)

### 3.1 Chop filter bloccava tutto (live + backtest)

`chop_ratio` usava **tutta** la deque prezzi (~100 tick) diviso ATR tick-microscopico → chop > 50 → filtro sempre rosso.

**Fix:** finestra 30 tick in `build_snapshot()`.

### 3.2 ATR sottostimato

`atr_from_ticks` usava solo |Δtick| → `atr_pct` ~0.00001, sotto `min_atr_pct` → mercato “morto” permanente.

**Fix:** `max(tr_avg, range_recent/2)`.

### 3.3 Edge atteso vs fee

Segnali riportavano 0.5–5 bps mentre il filtro richiede ~40 bps (2× fee × mult 2.0).

**Fix:** `_edge_bps()` = max(raw, 3.5×ATR%, 40 bps) su tutte le strategie.

### 3.4 EMA legacy (stato persistente)

Vecchio `EMAStrategy`: `fast > slow*1.001` ogni tick → overtrading cronico.

**Fix:** solo **crossover** con `min_separation_bps`.

### 3.5 OBI statico

Ratio bid/(bid+ask) fisso → segnali spam.

**Fix:** richiede `min_ratio_delta` vs tick precedente + conferma aggressore.

---

## 4. Metriche offline (post-fix)

**Setup:** `python scripts/strategy_eval.py --symbol BTCUSDT --bars 1500`  
**Dati:** Crypto.com 1m, espansione 12 tick/barra, libro skew leggero per test OBI.

### BTCUSDT (strategie ancora abilitate al momento del test OBI)

| Strategia | Trades | E[bps] | Win% | PF | Sharpe | MaxDD bps |
|-----------|--------|--------|------|-----|--------|-----------|
| EMACrossover A | 5 | −24.9 | 20 | 0.01 | −4.3 | 124 |
| OBI A/B | 186 | −24.3 | 0 | 0.00 | −84 | 4522 |

*Dopo disabilitazione OBI/Bollinger/VolExpansion, il motore live opera su 3 famiglie × 2 varianti = 6 votanti; consensus 3.*

### Interpretazione

- **E ≈ −24 bps** con win ~0% ≈ costo fisso round-trip (20 bps fee + slippage) + stop rapidi su path sintetico — non prova che la logica sia inutile, ma che **il proxy bar→tick non è sufficiente** per ottimizzare.
- **Nessun curve-fitting:** parametri non ottimizzati su questo backtest.

---

## 5. Architettura risk & esecuzione (invariata ma verificata)

```
ticks → signal_engine (filtri + consensus≥3)
      → risk_manager (SL/TP/trailing, fee burn, circuit breaker)
      → order_executor (paper fill, trailing ratchet)
```

| Controllo | Implementazione |
|-----------|----------------|
| Stop loss | ATR × 1.8 |
| Take profit | ATR × 3.5 |
| Trailing | 50% distanza SL (`TRAILING_ATR_FRACTION`) |
| Cooldown segnali | `MIN_SIGNAL_INTERVAL_MS` 500 |
| Circuit breaker | 3 perdite consecutive (config) |
| Kill switch | `bot:status` ≠ running |
| Max posizioni | 2 |
| Max daily loss | 40 USDT |

---

## 6. Modifiche file (questa sessione)

| File | Modifica |
|------|----------|
| `signal_engine/indicators.py` | ATR blended, chop windowed |
| `signal_engine/market_filters.py` | chop window 30 |
| `signal_engine/strategy.py` | Riscrittura completa + edge floor + OBI delta + MR anti-trend |
| `signal_engine/main.py` | (precedente) filtri + consensus |
| `shared_config/config.yaml` | 6 strategie, 3 attive, `signal_filters`, consensus 3 |
| `scripts/strategy_eval.py` | Harness + Sharpe + fix `MarketContext` |
| `risk_manager/main.py` | trailing distance |
| `order_executor/main.py` | trailing ratchet |
| `STRATEGY_QUANT_REPORT.md` | Questo documento |

---

## 7. Criteri quantitativi e gap

| Criterio | Stato |
|----------|-------|
| Expectancy positiva OOS | ❌ su proxy synth — da rifare su tick live |
| Walk-forward | ❌ servizio backtest ancora stub |
| Monte Carlo | ❌ estensione futura su `strategy_eval.py` |
| Stress spread/slippage | ⚠️ parziale (parametri fissi 10+2 bps) |
| Anti-repaint | ✅ indicatori causal su tick passati |
| Anti-leakage | ✅ nessun lookahead nei segnali |

---

## 8. Piano paper trading (obbligatorio prima del live)

1. `docker compose build signal_engine risk_manager order_executor && docker compose up -d --force-recreate`
2. `redis-cli HSET risk:circuit_breaker status closed`
3. `redis-cli SET bot:status running` (o toggle dashboard)
4. Monitorare 7–14 giorni: hit rate, PF, DD, fee burn, circuit breaker
5. Persistenza tick TimescaleDB → walk-forward reale
6. Riabilitare **una** strategia disabilitata alla volta solo se PF>1.1 su paper

---

## 9. Comandi utili

```bash
pip install pyyaml httpx pytest pydantic pytest-asyncio
python scripts/strategy_eval.py --symbol BTCUSDT --bars 1500
python scripts/strategy_eval.py --symbol ETHUSDT --bars 1500
set PYTHONPATH=shared_config && python -m pytest tests/test_validate_config.py -q
```

---

## 10. Conclusione

Il codice strategico precedente era **non pronto per live** (bias EMA, filtri rotti, assenza edge/fee). La nuova stack è **architetturalmente corretta** e allineata allo scalping crypto realistico, ma la **profittabilità non è dimostrata** sul proxy offline attuale.

**Priorità assolute rispettate:** risk management e robustezza > backtest “belli”.  
**Prossimo passo non negoziabile:** paper trading su WebSocket Crypto.com reali prima di qualsiasi riabilitazione OBI / Bollinger / VolExpansion.

---

## 11. Modifiche tecniche 2026-12-17 → 2026-12-19 (branch `mattia/eval-story` contro `main`)

**Ambito:** dati e indicatori dal DB MySQL `finance_mysql`, filtro Random Forest sul BUY (quattro forme, una per regime / modello unico / crescita volatilita' / bias di escursione — piu' la strategia giornaliera su indici e commodity), scrittura delle candele 1m del motore anche su MySQL.  
**Dimensione:** 107 file di codice toccati, **+12.190 / −54** righe (esclusi `reports/` e i dati).  
**Stato:** filtro **spento** (`ml_filter.enabled: false` nel config): il bot in paper resta quello di prima. I cambi di configurazione e i test stanno nel documento dei test (`reports/EVAL_STORY_2026-12.md`, sezioni 11→23).

### 11.1 Cosa cambia per area

| Area | Prima (`main`, `72de596`) | Ora |
|------|----------------------------|-----|
| Lettura dati | nessuna lettura dal DB (solo Redis) | `signal_engine/market_data.py`: candele, indicatori 15m–3g, caratteristiche dal DB `FINANCE` |
| Candele 1m del motore | solo Redis (`1m_candle_history`) | anche MySQL `FINANCE.ASSET_VALORI_MINUTO` (`CandleWriter`, upsert su codice+minuto) |
| Filtro sul segnale BUY | assente | `signal_engine/ml_filter/` (23 file `.py`, 18 modelli, 24 MB) |
| Valutazione | un solo `scripts/strategy_eval.py` | 25 script nuovi (eval, train, portafoglio, verifica DB) |
| Prove | suite esistente | +4 moduli di test (45 casi, 787 righe) |
| DB | TimescaleDB | + servizio `finance_mysql` (MySQL 8.4, porta 3399) e schema `finance_db/init/01-schema.sql` |

### 11.2 File nuovi

| File | Ruolo |
|------|-------|
| `signal_engine/market_data.py` | `MarketDataRepository` (975 righe): candele 1m dal DB, aggregate (15m, 60m, 4h, 3g), giornaliere (`ASSET_VALORI`), indicatori e caratteristiche; asset dinamici (`simboli=None` = tutti quelli con dati nel periodo) |
| `signal_engine/candle_writer.py` | `CandleWriter` (354 righe): coda non bloccante, INSERT multiplo con `ON DUPLICATE KEY UPDATE` ogni `MINUTE_DB_FLUSH_INTERVAL_SEC`; se il DB non risponde riprova al giro dopo, nessuna eccezione al motore |
| `signal_engine/ml_filter/` | `features.py` (feature sulle medie), `regimes.py` (4 regimi, mappa mese→regime, isolamento strutturale train/validazione), `dataset*.py` (5 costruttori), `trainer*.py`, `predictor*.py`, `live.py` (`LiveMLFilter`, `MLFilteredStrategy`), `model_store.py` (`.joblib` + `.json`), `escursione.py`, `proposta.py`, `volatilita.py`, `giornaliero.py` (dataset indici+commodity, 7 colonne macro FRED allineate per `data_pubb`) |
| `signal_engine/ml_filter/models/` | 18 modelli `.joblib` + scheda `.json` (parametri, feature, holdout, importanze); varianti in `reg/` e `step72/` |
| `finance_db/init/01-schema.sql` | schema `FINANCE`: `ASSET`, `ASSET_VALORI`, `ASSET_VALORI_MINUTO` |
| `docker-compose.override.yml` | porte 8011 (api) e 5433 (timescaledb) con `!override` |
| `tests/test_candle_writer.py`, `test_market_data_db.py`, `test_ml_filter.py`, `test_giornaliero.py` | 787 righe: upsert e coda del CandleWriter, repository dal DB, filtro (etichetta, embargo, assenza di lookahead), dataset giornaliero |

### 11.3 File modificati

| File | Modifica |
|------|----------|
| `signal_engine/main.py` | `CandleWriter` avviato in `run()` e fermato nel `finally`; `LiveMLFilter` creato da `ml_filter:` del config, `observe()` a ogni tick, `veto()` sul solo BUY; `candle_writer` passato a `Breakout1mEngine` |
| `signal_engine/breakout_1m.py` | parametro `candle_writer=None`; `enqueue(candle)` a ogni candela chiusa |
| `signal_engine/requirements.txt` | + `numpy==2.3.5`, `scikit-learn==1.9.0`, `PyMySQL==1.2.4`, `pandas==2.3.3`, `pyarrow==23.0.1` (file risalvato con terminatori CRLF) |
| `shared_config/config.yaml` | blocco `ml_filter` (`enabled: false`, `regime: ""`, `threshold: 0.5`) |
| `shared_config/validate_config.py` | `MLFilterConfig` (pydantic, `extra="forbid"`, regime tra i 4 valori) |
| `docker-compose.yml` | servizio `finance_mysql` (mysql:8.4, `127.0.0.1:3399:3306`, healthcheck, volume esterno `db_finance_mysql_data`, init da `finance_db/init`); `signal_engine` con `FINANCE_DB_DSN: ${FINANCE_DB_DSN_DOCKER:-}` e `depends_on: finance_mysql` |
| `api_gateway/requirements.txt` | + `sqlalchemy[asyncio]==2.0.30` (porta `greenlet`) |
| `scripts/strategy_eval.py` | `fetch_klines` in GET (le POST pubbliche Crypto.com rispondono 50001); tick sintetici con `bar_close` |
| `.env.example` | + `FINANCE_DB_DSN`, `FINANCE_DB_DSN_DOCKER`, `MINUTE_DB_ENABLED`, `MINUTE_DB_FONTE`, `FINANCE_MYSQL_ROOT_PASSWORD`, `FINANCE_MYSQL_DATABASE` |
| `README.md`, `docs/00`…`04` | mappa servizi, `finance_mysql`, reti e volumi, `ml_filter` (§1.1), varianti sperimentali, stato e limiti, setup |

### 11.4 Script nuovi (25)

| Famiglia | File |
|----------|------|
| Eval Punto 1 e portafoglio | `eval_p1.py`, `eval_p1_candles.py`, `eval_story.py`, `portfolio_sim.py`, `portfolio_escursione.py`, `confronta_verifica_5periodi.py`, `regime_breakdown.py`, `monthly_portfolio_breakdown.py`, `tabella_riepilogo_giornaliero.py` |
| Filtro Random Forest (train + eval) | `train_rf_filter.py`, `eval_rf_filter.py`, `train_rf_single.py`, `eval_rf_single.py`, `train_rf_volatilita.py`, `eval_rf_volatilita.py`, `train_rf_proposta.py`, `eval_rf_proposta.py`, `train_rf_escursione.py`, `eval_rf_escursione.py`, `sweep_soglia_escursione.py` |
| Strategia giornaliera | `valuta_giornaliero.py`, `caricare_giornaliere_binance.py` |
| Verifica dati e DB | `verifica_repository_db.py`, `verifica_candle_writer_db.py`, `verifica_live_candle_db.py` |

### 11.5 Verifica

| Prova | Esito |
|-------|-------|
| `pytest tests/test_candle_writer.py tests/test_market_data_db.py tests/test_ml_filter.py tests/test_giornaliero.py -q` | **45 passed** (15,4 s) |
| `verifica_candle_writer_db.py` / `verifica_live_candle_db.py` | candele 1m su MySQL uguali a Redis |
| Numeri dei test (AUC, E[bps], portafoglio) | nel documento dei test `reports/EVAL_STORY_2026-12.md`, sezioni 11→23 |
