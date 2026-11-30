# ATS integration: API design

**Status: a design. Nothing in this document is built.** It says where an applicant tracking system (ATS) would plug into what already exists, and what would have to be added. The client's ATS is not named in the brief, so this is vendor-neutral; the field names and the stage mapping change with the vendor, the shape does not.

## 1. Principles

1. **Two owners.** We own the screening data (answers, the agent's outcome, the transcript). The ATS owns the hiring pipeline (who is interviewed, offered, hired). We send the agent's outcome as a **recommendation**; moving or rejecting a person is done by a recruiter, or by a rule the client configures in the ATS. We never reject anyone in the ATS ourselves, which matters for automated decisions about people (GDPR Article 22). The ATS never edits a screening answer.
2. **Push on change, pull to reconcile.** Events go out as they happen; a periodic pull catches anything missed.
3. **Every message is safe to repeat.** A webhook retried, a click repeated or a replayed event changes nothing. We already work this way: the delivery key on outbound messages, the dedupe on inbound ones, and the `request_id` on recruiter actions (unique in `audit_events`).
4. **Minimal personal data, and only after consent.** A conversation that ended with consent declined is never sent. The phone number and the message text go only if the ATS needs them.
5. **Erasure travels, and the integration must not defeat it.** Nothing queued for the ATS may hold personal data that an erasure here would not delete.

## 2. Outbound: screening results to the ATS

**Events**

| Type | When | Sent for |
|---|---|---|
| `screening.completed` | a conversation reaches `qualified`, `disqualified` or `needs_review` | all three, with the reason |
| `screening.abandoned` | silence for the abandon period | only if the applicant had consented |
| `screening.updated` | a recruiter corrects an answer or records a decision here | the changed fields, and which were edited by a recruiter |
| `candidate.erased` | an erasure, on request or by retention | the candidate id and the ATS's own record id |

**Delivery: a transactional outbox.** An `ats_outbox` row is written in the same transaction as the change that causes it, so an event can never exist for a rolled-back change and a committed change cannot lose its event. There is no single place for that: completion is in `commit_turn`, abandonment in the silence handler (`_apply_silence`), an update in `apply_action`, and an erasure in `_erase`. Each writes its own row.

- **The outbox holds no personal data.** A row is only `(event_id, type, candidate_id, conversation_id, created_at, attempts, next_attempt_at, delivered_at)`. The payload is built at send time from the current data, so a row that is still waiting when a candidate is erased finds nothing to send, and `_erase` deletes that candidate's pending rows. The one event that must survive an erasure, `candidate.erased`, carries only the ATS's own record id (kept in a small `ats_links` table until then) and is deleted as soon as it is delivered.
- A worker claims due rows with `FOR UPDATE SKIP LOCKED`, the pattern the silence sweeper uses, so two workers are safe. A failure backs off (1 min, 5 min, 30 min, 2 h, then hourly) and, after a day, raises an alert. The event id is sent as an `Idempotency-Key`; one conversation's events go out in order.

**Payload** (`schema_version` lets the shape change without breaking a consumer):

```json
{
  "event_id": "9b2f…", "type": "screening.completed", "schema_version": 1,
  "occurred_at": "2026-11-27T15:04:00Z",
  "candidate_id": "b49b2e4c-…", "conversation_id": "512cae2a-…",
  "outcome": {"state": "qualified", "reason": null, "language": "es", "market": "es"},
  "recommendation": "advance",
  "answers": {
    "name": "Marta Gil", "licence": true, "city": "Madrid",
    "availability": ["part_time", "weekends"], "schedule": "evening",
    "experience_years": 2, "experience_platform": "Glovo", "start_date": "2026-12-15"
  },
  "open_points": [], "unvalidated": [],
  "consented_at": "2026-11-27T14:58:00Z",
  "transcript_url": "https://screening.example/recruiter/512cae2a-…"
}
```

`answers` are the typed values stored on the conversation (the `data` object of the recruiter record), not the display strings in the summary; `unvalidated` lists the fields whose status is `needs_review` (the recruiter record carries a status with each value); `open_points` come from the summary. A `screening.updated` event carries the same shape plus `"edited_by_recruiter": ["experience_years"]`. The transcript is a link behind a login, never inline.

**Recommended stage** (the client's pipeline decides):

| Our outcome | Recommendation to the ATS |
|---|---|
| `qualified` | ready for a recruiter call |
| `needs_review` | needs a human look, with the open point as a note |
| `disqualified`, `no_licence` / `out_of_area` | recommend rejection, with the reason; a recruiter confirms. Out of area is tagged as such |
| `abandoned` | no response |

## 3. Inbound: the ATS to us

Inbound events are signed and acknowledged within a second: the handler stores a job and returns, and a worker does the rest.

| Event | What we do |
|---|---|
| Application created | Store the ATS application id and the contact detail needed to message the applicant, nothing else: no answers, no profile. The screening still begins with the consent question in chat, and the lawful basis for contacting the person comes from their application. The channel itself (a phone-number channel such as WhatsApp) is not built and not designed here. |
| Stage changed by a recruiter in the ATS | Becomes a `disposition`, through the same `apply_action` as a click here, with the same rules. **Finished and consented:** applied. **Already in that state:** acknowledged, nothing changes. **Still in progress, or no consent:** refused; the event is kept and shown to the recruiter as an ATS decision that could not be applied, and it can be retried once the conversation ends. The `request_id` is `ats-<vendor>-<event id>` (8 to 64 letters, digits and hyphens, which is what the route accepts today), because every `request_id` shares one unique index. |
| Candidate deleted in the ATS | Erase the candidate here, one audit event, as an erasure does today. |

## 4. The API (all versioned under `/v1`)

**Authentication.** Machine clients use OAuth 2.0 client credentials (a short-lived bearer token) or, for a simple ATS, a per-integration API key; both are checked before any handler runs. Inbound webhooks carry `X-Signature: t=<unix time>,v1=<HMAC-SHA256 of "t.body">` with a per-ATS secret; a signature older than five minutes is rejected, which stops replays. **Missing today:** the recruiter side has no authentication at all, so none of this can be exposed until that check exists.

| Call | Request | Response |
|---|---|---|
| `GET /v1/screenings/{conversation_id}` | none | `200` with the payload above; `404` if unknown or erased |
| `GET /v1/screenings?updated_since=<time>&limit=100&cursor=<opaque>` | | `200 {items:[…], next_cursor}`; items are ordered by `updated_at`, then id, so a page boundary never skips or repeats a row |
| `GET /v1/erasures?since=<time>&cursor=` | | `200 {items:[{candidate_id, erased_at}]}`, from the audit trail, because an erased candidate no longer appears in the list above |
| `POST /v1/screenings/{conversation_id}/disposition` | `{request_id, action: "advance" or "reject"}` | `200 {ok, replayed, disposition}`; `404`; `409` if the conversation is unfinished, has no consent, or already has that decision |
| `DELETE /v1/candidates/{candidate_id}` | none | `200 {erased: true}`; `404` if already gone |
| `POST /v1/webhooks/{vendor}` (inbound) | the vendor's event | `202` once stored; `401` on a bad or stale signature; `200` for a duplicate |

Errors are `{error: {code, message}}` with the status above; a `429` carries `Retry-After`.

The first, fourth and fifth calls are thin wrappers over what exists: the recruiter detail endpoint already returns the answers and summary, and the decisions and erasure already exist with their idempotency. **New:** an `updated_at` column on `conversations` (it has none today, so `updated_since` is not possible), the `ats_outbox` and `ats_links` tables, and the `erasures` read over `audit_events`.

## 5. Where it would sit in the code

- A port in `core/ports.py` (`ATS`: push an event, fetch a record), like `Store` and `LLM`, so `core/` stays free of vendor imports.
- One adapter per vendor, `adapters/ats_<vendor>.py`, translating the payload to that vendor's calls.
- Outbox inserts in the four places above, one job loop in the worker. No change to the state machine or the rules.

## 6. Failure and reconciliation

- **ATS down:** events wait in the outbox, in order; an alert fires on the age of the oldest undelivered event.
- **Event lost or applied twice:** harmless by idempotency. A nightly pull compares both sides through `updated_since` and `erasures` and repairs differences.
- **Conflict:** a recruiter's decision in the ATS wins over one made here, because the pipeline is theirs.
- **Schema change:** consumers ignore unknown fields; a breaking change bumps `schema_version` and both versions are sent for a while.

## 7. Open questions

Which ATS, and does it have webhooks and custom fields? Who owns candidate identity, and how are repeat applicants matched (phone, email)? Does the client want the transcript in the ATS or only a link? If the client wants out-of-area waitlisting (we do not collect for one today), is it a pipeline stage or a tag? Does the client's legal advice allow recommending rejection at all, or only advancing?
