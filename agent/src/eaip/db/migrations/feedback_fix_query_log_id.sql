-- Feedback fix: link conversation_turns to query_log for analytics
-- Idempotent — safe to re-run.

ALTER TABLE conversation_turns
    ADD COLUMN IF NOT EXISTS query_log_id VARCHAR(36) REFERENCES query_log(id);

CREATE INDEX IF NOT EXISTS ix_conversation_turns_query_log_id
    ON conversation_turns (query_log_id);
