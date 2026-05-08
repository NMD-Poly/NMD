-- Tweet cache: Musk posts scraped from public aggregator sites
CREATE TABLE IF NOT EXISTS tweets (
    id TEXT PRIMARY KEY,          -- hash of (text + timestamp) for dedup
    text TEXT NOT NULL,
    timestamp TIMESTAMP NOT NULL,
    url TEXT,
    source TEXT,                  -- which scraper produced it
    fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    stale BOOLEAN DEFAULT FALSE   -- true when returned from cache after scraper failure
);

CREATE INDEX IF NOT EXISTS idx_tweets_timestamp ON tweets(timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_tweets_fetched_at ON tweets(fetched_at DESC);
