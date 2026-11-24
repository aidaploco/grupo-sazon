-- 001 made (conversation_id, direction, turn) unique for both directions. That is right
-- for inbound messages, but an outbound message with no inbound (the opening, and later
-- the nudges) has turn 0, so a second one would collide. Outbound sends are made
-- idempotent by delivery_key instead, which is what a retry needs.
DROP INDEX messages_turn_uq;
CREATE UNIQUE INDEX messages_inbound_turn_uq ON messages (conversation_id, turn)
    WHERE direction = 'in';
