-- Recruiter actions (advance, reject, override a field) are audited in the same table as erasures.
-- A request id makes a retried click a no-op: the unique index lets exactly one request through.
-- The detail still never holds what the person wrote: an override records which field, not its value.
ALTER TABLE audit_events ADD COLUMN request_id text;
ALTER TABLE audit_events ADD COLUMN conversation_id uuid;
CREATE UNIQUE INDEX audit_events_request_uq ON audit_events (request_id) WHERE request_id IS NOT NULL;
CREATE INDEX audit_events_conversation_idx ON audit_events (conversation_id);
