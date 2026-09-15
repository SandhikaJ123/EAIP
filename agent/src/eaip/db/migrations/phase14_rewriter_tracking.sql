-- Phase 14: Rewriter harm detection columns
-- Idempotent — safe to re-run. Both columns have safe defaults.

ALTER TABLE query_log
    ADD COLUMN IF NOT EXISTS was_rewritten BOOLEAN NOT NULL DEFAULT FALSE;

ALTER TABLE query_log
    ADD COLUMN IF NOT EXISTS rewritten_query TEXT NULL;

-- Index for analytics queries (filter by was_rewritten = TRUE)
CREATE INDEX IF NOT EXISTS ix_query_log_was_rewritten
    ON query_log (was_rewritten);
