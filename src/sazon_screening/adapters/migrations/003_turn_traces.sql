-- The behind-the-scenes record of each turn: what the model asked for, what code did with it,
-- and which reply went out. Written in the same transaction as the turn itself, so a turn that
-- loses the version race leaves no trace. It holds no copy of the candidate's message (that is
-- in messages, by message_id), so erasing messages does not leave a second copy here.
CREATE TABLE turn_traces (
    id               bigserial PRIMARY KEY,
    conversation_id  uuid NOT NULL REFERENCES conversations (id),
    message_id       uuid REFERENCES messages (id),
    turn             integer NOT NULL,
    trace            jsonb NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX turn_traces_conversation_idx ON turn_traces (conversation_id, turn);
