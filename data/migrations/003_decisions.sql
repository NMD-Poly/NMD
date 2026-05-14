-- Decisions: BUY / SKIP log for P&L tracking
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    market_id TEXT NOT NULL,
    question TEXT,
    direction VARCHAR(10) NOT NULL CHECK (direction IN ('YES', 'NO', 'NONE')),
    p_model FLOAT NOT NULL,
    p_market FLOAT NOT NULL,
    ev_roi FLOAT,
    recommended_size FLOAT,
    actual_size FLOAT,       -- what user actually entered (filled manually)
    decision VARCHAR(10) CHECK (decision IN ('BUY', 'SKIP')),
    decided_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    resolved_yes BOOLEAN,    -- filled after market closes
    pnl FLOAT,               -- actual profit/loss in USD (filled after close)
    notes TEXT
);

CREATE INDEX IF NOT EXISTS idx_decisions_decided_at ON decisions(decided_at DESC);
CREATE INDEX IF NOT EXISTS idx_decisions_direction  ON decisions(direction);
CREATE INDEX IF NOT EXISTS idx_decisions_resolved   ON decisions(resolved_yes);

-- Paper trading: simulated fills and bankroll config
CREATE TABLE IF NOT EXISTS paper_trades (
    id VARCHAR PRIMARY KEY,
    market_id VARCHAR NOT NULL,
    bracket VARCHAR NOT NULL,
    direction VARCHAR NOT NULL CHECK (direction IN ('YES', 'NO')),
    entry_price FLOAT NOT NULL,
    size FLOAT NOT NULL,
    p_model FLOAT NOT NULL,
    p_market FLOAT NOT NULL,
    kelly FLOAT,
    bankroll_before FLOAT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status VARCHAR NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    resolved_yes BOOLEAN,
    pnl FLOAT
);

CREATE TABLE IF NOT EXISTS paper_config (
    key VARCHAR PRIMARY KEY,
    value VARCHAR NOT NULL
);

INSERT OR IGNORE INTO paper_config (key, value) VALUES ('paper_bankroll', '1000.0');

-- Calibration summary view
CREATE OR REPLACE VIEW calibration_summary AS
SELECT
    direction,
    COUNT(*)                                                               AS total,
    SUM(CASE WHEN resolved_yes IS NOT NULL THEN 1 ELSE 0 END)            AS resolved,
    SUM(CASE WHEN (resolved_yes = TRUE  AND direction = 'YES')
              OR  (resolved_yes = FALSE AND direction = 'NO') THEN 1
             ELSE 0 END)                                                   AS wins,
    ROUND(
      AVG(CASE WHEN (resolved_yes = TRUE  AND direction = 'YES')
                 OR (resolved_yes = FALSE AND direction = 'NO') THEN 1.0
               WHEN resolved_yes IS NOT NULL THEN 0.0 END), 3
    )                                                                      AS win_rate,
    ROUND(SUM(COALESCE(pnl, 0)), 2)                                       AS total_pnl,
    ROUND(AVG(ev_roi), 4)                                                  AS avg_ev_roi
FROM decisions
WHERE decision = 'BUY'
GROUP BY direction;
