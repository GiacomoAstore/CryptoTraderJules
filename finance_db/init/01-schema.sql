-- Schema del database FINANCE (progetto finance di Mattia) usato da signal_engine/market_data.py
-- e da signal_engine/candle_writer.py.
-- Eseguito da MySQL al primo avvio, quando il volume dei dati e' vuoto
-- (/docker-entrypoint-initdb.d). Allineato alle entita' JPA del progetto finance
-- (Asset, AssetValori) piu' la tabella dei minuti.
CREATE DATABASE IF NOT EXISTS FINANCE CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE FINANCE;

-- utente del progetto (stesso nome/parola d'ordine di application.properties)
CREATE USER IF NOT EXISTS 'admin'@'%' IDENTIFIED WITH mysql_native_password BY 'Cartolibreria1';
GRANT ALL PRIVILEGES ON FINANCE.* TO 'admin'@'%';
FLUSH PRIVILEGES;

CREATE TABLE IF NOT EXISTS ASSET (
    codice VARCHAR(50) PRIMARY KEY,
    attivo INT,
    nome VARCHAR(250),
    tipo VARCHAR(50),
    periodicita VARCHAR(1),
    data_inizio DATETIME,
    data_fine DATETIME,
    last_updated DATETIME,
    popolarita INT,
    unita VARCHAR(50),
    upload VARCHAR(10),
    ritardo VARCHAR(2),
    borsa VARCHAR(50),
    note TEXT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS ASSET_VALORI (
    data DATETIME NOT NULL,
    codice VARCHAR(50) NOT NULL,
    data_pubb DATETIME,
    valore DECIMAL(15,6),
    valore_pubb DECIMAL(15,6),
    apertura DECIMAL(15,6),
    chiusura DECIMAL(15,6),
    minimo DECIMAL(15,6),
    massimo DECIMAL(15,6),
    volume DECIMAL(24,6),  -- allargato: il volume Investing.com supera 1e9
    fonte VARCHAR(50),
    PRIMARY KEY (data, codice),
    CONSTRAINT fk_asset_valori_asset FOREIGN KEY (codice) REFERENCES ASSET(codice)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE INDEX idx_asset_valori_codice_data ON ASSET_VALORI (codice, data);

-- Candele da un minuto: qui scrive CandleWriter (signal_engine) le candele 1m
-- chiuse dal motore, con fonte 'cryptocom_live'. Chiave (codice, data), data =
-- minuto di apertura in UTC; una riscrittura aggiorna la riga (ON DUPLICATE KEY UPDATE).
CREATE TABLE IF NOT EXISTS ASSET_VALORI_MINUTO (
    data DATETIME NOT NULL COMMENT 'minuto di apertura, UTC',
    codice VARCHAR(50) NOT NULL,
    apertura DECIMAL(15,6) DEFAULT NULL,
    massimo DECIMAL(15,6) DEFAULT NULL,
    minimo DECIMAL(15,6) DEFAULT NULL,
    chiusura DECIMAL(15,6) DEFAULT NULL,
    volume DECIMAL(24,8) DEFAULT NULL,
    volume_quote DECIMAL(24,8) DEFAULT NULL,
    numero_trade INT DEFAULT NULL,
    volume_taker_base DECIMAL(24,8) DEFAULT NULL,
    volume_taker_quote DECIMAL(24,8) DEFAULT NULL,
    fonte VARCHAR(50) DEFAULT NULL,
    PRIMARY KEY (codice, data),
    CONSTRAINT fk_asset_valori_minuto_asset FOREIGN KEY (codice) REFERENCES ASSET (codice)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
