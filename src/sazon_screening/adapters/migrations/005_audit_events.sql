-- What was done to a person's data, kept after the data itself is gone. A row says what happened,
-- who did it, to which candidate id and how much was removed. It never holds what the person
-- wrote, their phone or their name: those are exactly what an erasure removes.
CREATE TABLE audit_events (
    id               bigserial PRIMARY KEY,
    at               timestamptz NOT NULL DEFAULT now(),
    action           text NOT NULL,
    actor            text NOT NULL,
    candidate_id     uuid NOT NULL,
    detail           jsonb NOT NULL DEFAULT '{}'
);
CREATE INDEX audit_events_candidate_idx ON audit_events (candidate_id);

-- Insert only, for real: an audit row can be neither edited nor deleted.
CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END;
$$;
CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
