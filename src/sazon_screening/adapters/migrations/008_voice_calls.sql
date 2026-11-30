-- One row each time the page is given a token to start a call: what the daily cap counts. It holds
-- no words and no names, and goes with the conversation when a candidate is erased.
CREATE TABLE voice_calls (
    id bigserial PRIMARY KEY,
    conversation_id uuid NOT NULL REFERENCES conversations (id) ON DELETE CASCADE,
    started_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX voice_calls_started_idx ON voice_calls (started_at);
