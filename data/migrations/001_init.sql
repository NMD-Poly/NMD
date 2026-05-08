-- ============================================================
-- DuckDB SCHEMA INITIALIZATION
-- Polymarket Prediction System
-- ============================================================
-- Migration: 001_init

-- Markets table: Stores Polymarket event metadata and current prices
CREATE TABLE IF NOT EXISTS markets (
    id TEXT PRIMARY KEY,
    question TEXT NOT NULL UNIQUE,
    yes_price FLOAT CHECK (yes_price >= 0 AND yes_price <= 1),
    no_price FLOAT CHECK (no_price >= 0 AND no_price <= 1),
    volume FLOAT NOT NULL DEFAULT 0,
    close_date DATE NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    last_updated TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- Estimates table: Stores LLM probability estimates for each market
CREATE TABLE IF NOT EXISTS estimates (
    id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    p_model FLOAT NOT NULL CHECK (p_model >= 0 AND p_model <= 1),
    confidence_low FLOAT CHECK (confidence_low >= 0 AND confidence_low <= 1),
    confidence_high FLOAT CHECK (confidence_high >= 0 AND confidence_high <= 1),
    factors JSON,
    model_version TEXT,
    prompt_hash TEXT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (market_id) REFERENCES markets(id) ON DELETE CASCADE
);

-- Signals table: Trading signals generated from estimates
CREATE TABLE IF NOT EXISTS signals (
    id TEXT PRIMARY KEY,
    estimate_id TEXT NOT NULL,
    edge FLOAT NOT NULL,
    direction VARCHAR(10) CHECK (direction IN ('YES', 'NO', 'NONE')),
    kelly_fraction FLOAT NOT NULL CHECK (kelly_fraction >= 0 AND kelly_fraction <= 0.25),
    bankroll_input FLOAT,
    recommended_size FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (estimate_id) REFERENCES estimates(id) ON DELETE CASCADE
);

-- Order book snapshots: Historical bid/ask data for analysis
CREATE TABLE IF NOT EXISTS order_book_snapshots (
    id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    bids JSON NOT NULL,  -- Array of [price, quantity]
    asks JSON NOT NULL,  -- Array of [price, quantity]
    mid_price FLOAT,
    spread FLOAT,
    captured_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (market_id) REFERENCES markets(id) ON DELETE CASCADE
);

-- Calibration tracking: Compare predictions vs. actual outcomes
CREATE TABLE IF NOT EXISTS calibration (
    id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    estimate_id TEXT,
    p_predicted FLOAT CHECK (p_predicted >= 0 AND p_predicted <= 1),
    p_actual FLOAT CHECK (p_actual >= 0 AND p_actual <= 1),
    resolved_at DATE,
    brier_score FLOAT,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (market_id) REFERENCES markets(id) ON DELETE CASCADE,
    FOREIGN KEY (estimate_id) REFERENCES estimates(id) ON DELETE SET NULL
);

-- ============================================================
-- INDEXES FOR PERFORMANCE
-- ============================================================

CREATE INDEX IF NOT EXISTS idx_markets_close_date ON markets(close_date);
CREATE INDEX IF NOT EXISTS idx_estimates_market_id ON estimates(market_id);
CREATE INDEX IF NOT EXISTS idx_estimates_created_at ON estimates(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_signals_estimate_id ON signals(estimate_id);
CREATE INDEX IF NOT EXISTS idx_signals_direction ON signals(direction);
CREATE INDEX IF NOT EXISTS idx_order_book_market_id ON order_book_snapshots(market_id);
CREATE INDEX IF NOT EXISTS idx_calibration_resolved_at ON calibration(resolved_at);

-- ============================================================
-- VIEWS FOR ANALYSIS
-- ============================================================

-- Latest estimates per market
CREATE OR REPLACE VIEW latest_estimates AS
SELECT
    m.id,
    m.question,
    m.yes_price as p_market,
    e.p_model,
    e.confidence_low,
    e.confidence_high,
    (e.p_model - m.yes_price) as edge,
    e.created_at,
    ROW_NUMBER() OVER (PARTITION BY m.id ORDER BY e.created_at DESC) as rn
FROM markets m
LEFT JOIN estimates e ON m.id = e.market_id
WHERE rn = 1;

-- Signal summary
CREATE OR REPLACE VIEW signal_summary AS
SELECT
    direction,
    COUNT(*) as count,
    AVG(kelly_fraction) as avg_kelly,
    AVG(ABS(edge)) as avg_edge_magnitude,
    MAX(created_at) as latest_signal
FROM signals
GROUP BY direction;

