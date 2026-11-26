-- The sweeper looks for conversations that have been waiting on an applicant for a while. Only
-- the two states it acts on are indexed, so the index stays small as conversations finish.
CREATE INDEX conversations_silence_idx ON conversations (pending_since)
    WHERE state IN ('in_progress', 'stalled');
