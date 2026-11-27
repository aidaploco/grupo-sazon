-- Why a recruiter changed an answer. It lives in field_history, not in audit_events, on purpose:
-- it is free text about a person, so an erasure must be able to remove it.
ALTER TABLE field_history ADD COLUMN reason text;

-- Answers a recruiter has already changed carry the marker too, so the summary never presents a
-- recruiter's edit as the candidate's own words.
UPDATE conversations c
SET fields = jsonb_set(c.fields, ARRAY[h.field, 'edited_by'], '"recruiter"')
FROM (
    SELECT DISTINCT ON (conversation_id, field) conversation_id, field, source
    FROM field_history ORDER BY conversation_id, field, id DESC
) h
WHERE h.conversation_id = c.id AND h.source = 'recruiter' AND c.fields ? h.field;
