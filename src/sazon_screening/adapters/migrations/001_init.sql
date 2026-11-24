-- Candidates and conversations are separate: reapplying opens a new conversation
-- for the same candidate (Phase 1 §2).
CREATE TABLE candidates (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    phone_e164  text,
    created_at  timestamptz NOT NULL DEFAULT now(),
    erased_at   timestamptz
);
CREATE UNIQUE INDEX candidates_phone_uq ON candidates (phone_e164) WHERE phone_e164 IS NOT NULL;

CREATE TABLE conversations (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    candidate_id     uuid NOT NULL REFERENCES candidates (id),
    channel          text NOT NULL,
    market           text NOT NULL CHECK (market IN ('es', 'mx')),
    state            text NOT NULL CHECK (state IN
        ('new', 'in_progress', 'stalled', 'qualified', 'disqualified', 'needs_review', 'abandoned')),
    consented_at     timestamptz,
    outcome_reason   text,
    pending_field    text,
    -- a decision waiting on a yes/no, e.g. 'confirm_city:Madrid'
    pending_outcome  text,
    pending_since    timestamptz,
    language         text NOT NULL DEFAULT 'es' CHECK (language IN ('es', 'en')),
    -- the current view; field_history is the record
    fields           jsonb NOT NULL DEFAULT '{}',
    reask_counts     jsonb NOT NULL DEFAULT '{}',
    notes            jsonb NOT NULL DEFAULT '[]',
    flagged          boolean NOT NULL DEFAULT false,
    disposition      text,
    nudges_sent      integer NOT NULL DEFAULT 0,
    -- bumped on every committed turn; the conditional update compares it
    version          integer NOT NULL DEFAULT 0,
    started_at       timestamptz NOT NULL DEFAULT now(),
    ended_at         timestamptz
);
CREATE INDEX conversations_state_pending_idx ON conversations (state, pending_since);
CREATE INDEX conversations_candidate_idx ON conversations (candidate_id);

CREATE TABLE messages (
    id                   uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    conversation_id      uuid NOT NULL REFERENCES conversations (id),
    channel              text NOT NULL,
    direction            text NOT NULL CHECK (direction IN ('in', 'out')),
    turn                 integer NOT NULL,
    external_message_id  text,
    delivery_key         text,
    body                 text NOT NULL,
    line_id              text,
    language             text,
    created_at           timestamptz NOT NULL DEFAULT now(),
    processed_at         timestamptz
);
-- A redelivered inbound message is a no-op; so is a retried outbound send.
CREATE UNIQUE INDEX messages_inbound_uq ON messages (channel, external_message_id)
    WHERE direction = 'in';
CREATE UNIQUE INDEX messages_delivery_uq ON messages (delivery_key)
    WHERE delivery_key IS NOT NULL;
CREATE UNIQUE INDEX messages_turn_uq ON messages (conversation_id, direction, turn);

CREATE TABLE transitions (
    id               bigserial PRIMARY KEY,
    conversation_id  uuid NOT NULL REFERENCES conversations (id),
    from_state       text NOT NULL,
    to_state         text NOT NULL,
    trigger          text NOT NULL,
    actor            text NOT NULL,
    at               timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE field_history (
    id               bigserial PRIMARY KEY,
    conversation_id  uuid NOT NULL REFERENCES conversations (id),
    field            text NOT NULL,
    value            jsonb,
    status           text NOT NULL,
    source           text NOT NULL CHECK (source IN ('candidate', 'correction', 'recruiter')),
    outcome          text NOT NULL,
    message_id       uuid REFERENCES messages (id),
    at               timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX field_history_conversation_idx ON field_history (conversation_id);

-- "Insert only": history rows are never edited. Deleting stays possible, because
-- erasure on request (Phase 1 §6) removes them and leaves an audit event instead.
CREATE FUNCTION forbid_update() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is insert-only', TG_TABLE_NAME;
END;
$$;
CREATE TRIGGER transitions_no_update BEFORE UPDATE ON transitions
    FOR EACH ROW EXECUTE FUNCTION forbid_update();
CREATE TRIGGER field_history_no_update BEFORE UPDATE ON field_history
    FOR EACH ROW EXECUTE FUNCTION forbid_update();
