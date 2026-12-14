# Inbox Agent

New email enters RECEIVED. No model calls, classification, drafting or delivery run during ingestion.

## Adding email

Use **Add Email** for one message. Received time uses your browser's local time and is stored and displayed in UTC. **Import** accepts a UTF-8 [JSON array](public/templates/emails.json) or [CSV](public/templates/emails.csv) of 1 to 500 records up to 2 MiB. CSV fields containing commas, quotes or line breaks must be double quoted, with embedded quotes doubled.

Fill every field before uploading. Use this blank structure for JSON and the same field names for CSV.

```json
[
  {
    "sender_name": "",
    "sender_email": "",
    "subject": "",
    "body": "",
    "received_at": ""
  }
]
```

Use ISO 8601 timestamps with Z or an explicit offset, such as 2026-12-13T09:30:00+05:30. Maximum lengths are 120 characters for name, 254 for email address, 500 for subject and 50,000 for body. Do not include status or classification fields.

The importer saves valid rows together and reports invalid or duplicate records by one-based record number excluding the CSV header. Files with invalid syntax are rejected. Reimporting the same normalized sender address, subject, body and UTC timestamp keeps the existing message. A different timestamp creates a new message. New messages start a thread unless a reply or reopening matches a prior delivered message from the same sender and normalized subject.

## HTTP API

- POST /api/v1/emails accepts one JSON object.
- POST /api/v1/emails/import accepts multipart field file, application/json arrays or text/csv.
- POST /api/v1/emails/seed reads the optional local data/seed_emails.json using the same rules.
- GET /api/v1/emails supports q, view, status, category, urgency, page and limit (default 20, maximum 100). The API defaults to all mail. The dashboard defaults to inbox. Sidebar totals are independent of search filters.
- GET /api/v1/emails/{id} shows one stored email.

## Local setup

Use Node.js 24 or newer. From this directory in PowerShell, run `npm.cmd ci` on a fresh checkout, then `npm.cmd run dev`. Open [the inbox](http://127.0.0.1:3002/) or [the health check](http://127.0.0.1:3002/api/v1/health).

From the repository root, `.\.venv\Scripts\python.exe run.py` starts implemented services. Use `--only task2` for the inbox alone. The launcher reuses recognized running services.

The server reads the root `.env` with process variables taking priority. Use the existing `.env.example` for variable names. For local testing set `OFFLINE_MOCK_MODE=true`. Task 1 defaults to `http://localhost:8001`. The local dashboard listens on port 3002. Model variables are `CLAUDE_FAST_MODEL` and `CLAUDE_BALANCED_MODEL`. Offline mode needs no API key. Live processing requires ANTHROPIC_API_KEY and can incur charges. Never put secrets in public variables.

## Storage and health

The first request applies versioned Drizzle migrations and initializes eight disabled category records in the ignored `data/inbox.db`. The mailbox contains no seed email. After changing the schema, use `npm.cmd run db:generate` and review the SQL and metadata.

The health response returns HTTP 200 when the local inbox is available. If Task 1 is unreachable, the response reports `degraded` and `KB_UNAVAILABLE`. An invalid configuration or local database failure returns HTTP 503. The health probe shares a 1.5-second deadline across up to three attempts. Knowledge requests have a 10-second timeout per attempt.

## Triage

Use **Process Email** on a received message or **Process Pending Emails** for up to ten oldest pending messages, including manual entries. At most two claims can run concurrently. Interrupted claims expire after five minutes. Successful classification moves mail to TRIAGED. Risk, uncertainty or missing evidence can route it to NEEDS_HUMAN_INPUT. Processing never creates drafts or sends messages.

Keep both services in offline mode for local checks. Classification and tool decisions are simulated, but product questions still reach the configured Task 1 HTTP service. Live mode sends customer content to Claude. Cost figures for known models are estimates based on reported token counts, excluding Task 1. Use this local dashboard only in a trusted environment.

## Verification

Run `npm.cmd run typecheck`, `npm.cmd run lint`, `npm.cmd test`, and `npm.cmd run build`. Use `npm.cmd start` to serve the production build on the same port after stopping the development server. Vitest uses temporary file-backed and in-memory SQLite databases and mocked HTTP responses. After building, run npm.cmd run test:integration with the repository Python virtual environment available to exercise both offline servers using temporary databases.

## Phase 3.4 — Unsent customer replies

Open a classified email and select **Generate Draft**. Confirm the mode first. Ingestion and triage never start drafting. Drafts are private, read-only and unsent. This local dashboard has no authentication layer. Keep it on a trusted machine.

| Endpoint | Behaviour |
| --- | --- |
| POST /api/v1/emails/{id}/draft | Empty body or an empty JSON object only. Returns 201 with a saved draft, including a safe holding draft when applicable. |
| GET /api/v1/emails/{id}/draft | Returns 200 with the active unsent draft or 404. |
| GET /api/v1/emails/{id} | Includes the active draft or null. |
| GET /api/v1/emails?view=drafts | Lists emails with unsent drafts, including items that also need review. |

Responses use the existing success, message, data and error envelope. Unknown fields and query overrides on the draft route are rejected. POST rejects cross-origin submissions (403), malformed input (400), payloads over 256 bytes (413), unsupported content types (415), unknown email IDs (404) and duplicate, unsafe or ineligible requests (409). Only TRIAGED or NEEDS_HUMAN_INPUT emails with a valid classification and no prior draft can generate one. An interrupted claim expires after five minutes. Generation alone never sends mail.

### Voice and model configuration

Set optional values in the root .env and restart Task 2.

```dotenv
INBOX_COMPANY=Support Team
INBOX_SIGN_OFF=Kind regards,
INBOX_TONE=warm
INBOX_APPROVED_MEMORY_IDS=
```

Tone accepts warm, formal or concise. Only enter a company name and a conventional sign-off. Financial and escalation safeguards cannot be relaxed through the voice profile. The current memory schema does not have an approval flag. Explicitly allowlist approved memory IDs separated by commas. Only active matching-category guidance is read, up to five entries. Offline simulation recognizes a single exact preference such as “Use a formal tone.” No rules are created or changed.

The draft_reply v1 prompt uses CLAUDE_BALANCED_MODEL provisionally. Keep OFFLINE_MOCK_MODE=true in both services for zero-spend checks. OFFLINE MOCK MODE simulates composition locally. LIVE sends redacted message context and permitted passages to Claude. The router permits three attempts with a 15-second timeout per attempt. Unsupported output or a failed model call produces a LOCAL FALLBACK for human review. The failed attempt remains visible in telemetry.

For product claims Task 2 checks up to two requirement-level citations from triage against current Task 1 search results. Unknown, historical preview-only, changed or unsupported evidence cannot authorize instructions. Missing answers and risks stay visible in Needs review. Email status, draft and model telemetry are written atomically. The additive migration leaves existing draft metadata nullable.

After building, npm.cmd run test:integration verifies both services with temporary databases. Running Generate Draft in the normal dashboard writes a persistent draft and can change that email's status.

## Phase 3.5 — Human review, learning and measurement

Open a persisted draft in the Inbox and review its evidence and safety flags. Select Accept unchanged, Edit draft, Write independently or Reject draft. An independent response starts with a blank body. Rejection requires a reason. A reviewer ID is a self-reported local identifier, not an authenticated identity. Use this app in a trusted environment only.

Recording a decision is final for that draft. The immutable application record in draft_feedback stores the original, final (null for rejection), action, comments, warnings, reviewer, time, category, execution mode, model, prompt and applied memory IDs. Review never sets sent fields. Live corrections reset the category streak. The mailbox shows approved or rejected separately from the original email processing state. No delivery, simulated delivery, or graduation occurs.

| HTTP API | Behaviour |
| --- | --- |
| POST /api/v1/emails/{id}/review | JSON with draft_id, reviewer, action (ACCEPT, EDIT, REWRITE, REJECT), optional comments. EDIT and REWRITE require subject and body. REJECT requires comments and forbids reply fields. ACCEPT uses the original by default and validates any submitted text. |
| GET /api/v1/emails/{id}/review | Saved feedback. Email detail also includes review. |
| GET /api/v1/learnings | Memories and decision history. Optional category parameter. |
| POST /api/v1/learnings/{id}/approve or /reject | JSON with reviewer and current integer version. Pending candidates only. |
| POST /api/v1/learnings/{id}/undo | Same payload. Toggle between APPROVED and INACTIVE. |
| GET /api/v1/quality | Overall, category and draft execution mode summaries. Optional UTC ISO cutoff parameter. |

The review transaction uses a unique draft ID and an immediate SQLite lock. Invalid data returns 400, missing records 404, duplicates and conflicts 409. Review creation returns 201. Extraction occurs after the review commits. A failure leaves feedback intact and returns its learning outcome. A committed decision cannot be resubmitted. A separate extraction attempt can be explicitly requested after failure.

### Normalization and metrics

Normalize CRLF and CR to LF. Remove spaces and tabs from line ends and trailing whitespace at the end. Remove the exact configured signature when separated by a blank line, using the signature snapshot for new drafts and current configuration for older drafts. Preserve case, punctuation, leading and internal whitespace and all other wording. Compare both subject and body, separated by LF. A normalized change cannot be accepted unchanged. A rewrite must change the body. Unchanged acceptance is the number of explicit ACCEPT decisions divided by all reviewed drafts, including rejections. Pending drafts do not enter the denominator. This is an approval metric only.

Edit distance is the minimum insertions plus deletions on Unicode code points divided by the combined normalized lengths. A replacement costs two operations. Rejections have no distance and are excluded from mean distance. Empty groups return null rates. The quality endpoint compares reviews without and with applied memory IDs by default. Supplying cutoff compares review timestamps before and at/after that instant. These observational comparisons do not demonstrate causation or live model quality. Draft execution modes are broken out separately.

### Controlled learning

Visit /learnings. Extraction uses the balanced router with extract_learning v1 when configured. Offline mode or missing credentials select deterministic simulated extraction. Customer mail is excluded from extraction. Only bounded, validated feedback and draft data are used. The output vocabulary permits formal, warm or concise preferences, factual review flags, or no signal. Factual flags cannot become drafting instructions. Verified product passages still come solely through Task 1. New candidates start inactive. One approved style preference per category and context (urgent, concern or standard) is allowed. Undo deactivates it, and another version-checked undo restores it if compatible. Existing drafts keep their original applied IDs. Source comparison is available via the feedback link. No free-form corrected passages are stored as memory instructions.

INBOX_APPROVED_MEMORY_IDS remains an explicit approval mechanism only for active LEGACY records. It cannot override pending, rejected or inactive managed decisions. Managed rules take precedence. Legacy guidance is limited to five matching entries of up to 500 characters each. Offline generation accepts only the first recognized tone preference. The dashboard shows self-reported moderation IDs and version history. No email transport is configured.

### Review API details and recovery

All endpoints below use the existing JSON envelope with success, message, data and error. POST requires same-origin application/json, no query parameters, at most 48,000 bytes and no unrecognized fields. Reviewer IDs are local aliases of 1–64 letters, digits, dots, underscores or hyphens. Subjects are one line up to 600 characters, bodies up to 8,000 characters, and comments up to 1,000. Cross-origin writes return 403 and oversized bodies return 413. Submitted delivery flags or state overrides are rejected.

* POST /api/v1/emails/{id}/review returns data.feedback and data.learning. The immutable feedback includes original and final text, warnings, reviewer, draft mode, model, prompt, category, memory IDs and review time. GET on the same path returns the feedback directly. GET /api/v1/emails/{id} includes review alongside draft and triage.
* POST /api/v1/feedback/{id}/retry takes the feedback ID and JSON {"attempt":1} with the current attempt number. It returns 200 with data.learning. Use Retry learning on /learnings after a failure or an interrupted two-minute lease. A completed, running or stale attempt returns 409. No automatic replay. The feedback and initial claim commit together. The candidate, telemetry and completion state commit together. Extraction can be retried independently of any grade.
* GET /api/v1/learnings?category=quote filters by an optional category. Each entry includes version, state, source feedback ID, duplicate/conflict indicator and history. POST /api/v1/learnings/{id}/approve, POST /api/v1/learnings/{id}/reject and POST /api/v1/learnings/{id}/undo all require JSON such as {"reviewer":"lead","version":1}. The updated record is returned. Version checks and decision history share a transaction.
* GET /api/v1/quality?cutoff=2026-01-01T00:00:00.000Z returns counts, acceptance_rate, mean_distance, judge_count, judge_score, latest_20, before and after, with category and execution-mode breakdowns. Rates range from 0 to 1. The date control at /learnings uses midnight UTC. Each latest_20 group uses its own 20 most recent reviews. No grade is represented as null.

INBOX_REVIEW_JUDGE defaults to false. If explicitly enabled with true, a live key and live mode, only reviews of live drafts can request an additional paid balanced-model assessment of the original unsent draft. The judge/v1 prompt grades evidence-based accuracy and tone from 1 to 5 each. Their sum divided by 10 is averaged over graded reviews only. Missing, failed and offline scores remain ungraded. Either grade below 4 resets category eligibility without changing approval. Leave judging disabled and OFFLINE_MOCK_MODE=true for local verification. A learning retry in live mode may also incur charges.

For reproducible checks, run npm.cmd test then npm.cmd run build and npm.cmd run test:integration. The three paired offline examples use a prescribed style target for a quote, a new project and a follow-up. The HTTP scenario uses two scripted reviews. The tests measure preference application, not genuine Claude quality.

### Extraction status and one-time offline re-evaluation

The email detail and review history render the saved extraction, including outcome, attempt, state and current candidate status. GET /api/v1/emails/{id} and GET /api/v1/emails/{id}/review return data.extraction. POST /api/v1/emails/{id}/review returns the same field with data.feedback and data.learning. A null extraction means no attempt was recorded, such as for an unchanged approval.

Use **Re-evaluate feedback offline** on eligible historical reviews only. POST /api/v1/feedback/{feedbackId}/reevaluate accepts JSON such as {"attempt":1,"reviewer":"lead"}. The server requires an unversioned completed NO_SIGNAL extraction from an offline draft, safe saved feedback, no candidate, and the exact current attempt. This is an explicit one-time action. It uses offline-style-v2 even when live credentials exist. Each replacement archives the previous result, attempt, extractor if known, action, time and re-evaluation reviewer ID. Old attempts superseded before the migration cannot be reconstructed. The saved review is immutable. A stale request or a second re-evaluation returns 409. New candidates require approval. Failed or interrupted attempts use the separate retry action.

An older classification is never changed by this migration. Verify quotation recognition on fresh messages or use the isolated integration test.

## Delivery and eligibility (3.6–3.8)

Run npm.cmd ci from Task 2 on a fresh checkout. Keep OFFLINE_MOCK_MODE=true on both services and INBOX_REAL_DELIVERY=false and INBOX_AUTONOMY=false. Startup applies additive migration 0007. Use the trusted local dashboard. Review a draft, open Delivery confirmation, enter an operator alias and confirm Simulate delivery. In Learning & quality expand Genuine unchanged deliveries by category for the counters, emergency controls and latest 100 decisions and attempts. A simulated attempt leaves the draft unsent. For any live attempt consult the delivery log over the review label. UNKNOWN is potentially delivered. Never retry it blindly.

Only a LIVE original and LIVE human ACCEPT with zero normalized distance, followed by a distinct confirmed receipt, earn credit. Compare subject and body with CRLF/CR converted to LF, trailing spaces/tabs removed per line, trailing whitespace stripped and the exact saved signature after a blank line excluded from the body. Preserve case and interior whitespace. The streak follows confirmation order within one exact category and the same low-risk context. Other categories, automatic sends, simulations, pending approvals and duplicate submissions earn no credit.

Both classification and draft must be HIGH, ready, without warnings, gaps, unanswered requirements, follow-up needs, negative sentiment, high urgency, injection or sensitive financial, legal or security indicators. Refund, complaint and other are excluded. Product questions need answered high-confidence coverage with matching citations for every requirement. Ineligible cases stay manual. The risk checks are conservative heuristics. A live edit, rewrite, rejection, changed or unsafe delivery, failed or uncertain delivery, manual revoke, flagged automatic reply, accuracy or tone below 80%, or detected reopening resets progress and disables automation. Reply detection uses sender and subject after stripping Re prefixes and can over-reset on benign replies. Stop disables all categories and clears progress. Resume leaves them disabled. An already dispatched provider request cannot be recalled.

At 20, eligibility alone grants no authority. For future deployment only, use private server settings INBOX_OPERATOR_KEY (random, 24+ characters), INBOX_DELIVERY_URL (HTTPS), INBOX_DELIVERY_TOKEN, OFFLINE_MOCK_MODE=false and INBOX_REAL_DELIVERY=true. Automation additionally needs INBOX_AUTONOMY=true plus explicit enable for each eligible category. Use an access-controlled environment with trusted reviewers. The shared operator key is not individual login authentication.

The gateway receives POST JSON {id,to,subject,body}, bearer authentication and Idempotency-Key equal to id. Require durable provider deduplication and HTTP 200 with {id,status:"DELIVERED",receipt} only after final delivery. A queued or accepted message is insufficient. Only {id,status:"RETRY",accepted:false} allows another attempt, maximum three with eight seconds each. FAILED with accepted:false is final. Timeout, malformed response or duplicate receipt becomes UNKNOWN. An interrupted reservation older than 90 seconds becomes UNKNOWN on the next delivery request. Reconcile with the provider manually. One durable reservation per draft and mode prevents resubmission. Live attempts serialize by category.

Under /api/v1 use same-origin JSON POST with actor (alias), confirm:true and X-Operator-Key except for simulation. GET autonomy returns categories, revisions and recent history.

- emails/{id}/send takes draft_id and mode SIMULATION or LIVE. Only the stored approved reply can be sent.
- emails/{id}/dispatch takes draft_id and mode LIVE from a trusted automation caller. The service checks active authorization and safety again, with no individual approval or model-controlled delivery action. No scheduler runs by default.
- emails/{id}/audit takes rating GOOD or FLAGGED_BAD for an automatic delivery and optional accuracy and tone from 0 to 1.
- autonomy/{category}/enable requires the current revision. Use autonomy/{category}/revoke or autonomy/all/stop and autonomy/all/resume for overrides.

## Student evaluation

Copy evals/emails.json outside source control. Replace the empty array with up to 500 unique student-written records. Each record contains email (the five import fields sender_name, sender_email, subject, body, received_at with timezone), category (enum or null for blocked classification), review (boolean expecting human handling or unresolved requirements), optional sources (exact article titles) and optional reference (target reply body). Do not commit personal data.

With Task 1 running in offline mode, run npm.cmd run eval -- --file path/to/cases.json. Task 2 uses an isolated in-memory inbox and its normal HTTP knowledge tools. No dispatch occurs. Results include category and review agreement, grounded requirement and citation matches, reference similarity (one minus normalized edit ratio, zero for a missing expected reply), latency, Task 2 tokens and estimated USD excluding Knowledge Brain. Null means unavailable. Reference similarity is not acceptance.

Optionally append --reviews path/to/current-schema-snapshot.db for read-only human acceptance, edit distance, judge scores, latest 20 and comparisons without versus with applied guidance by category and execution mode. Use consistent SQLite backups. Cohorts are observational, not proof of improvement. For the synthetic graduation and revocation checks run npm.cmd test -- tests/delivery.test.ts.

Only for separately authorized paid evaluation, --live requires offline mode disabled, matching Task 1 mode and a configured Anthropic key. Adding --compare repeats the dataset with CLAUDE_FAST_MODEL and CLAUDE_BALANCED_MODEL exchanged. Check per-call success and fallback modes before interpreting results. No student results or live scores are bundled.
