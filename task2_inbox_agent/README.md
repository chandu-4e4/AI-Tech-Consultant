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

The importer saves valid rows together and reports invalid or duplicate records by one-based record number excluding the CSV header. Files with invalid syntax are rejected. Reimporting the same normalized sender address, subject, body and UTC timestamp keeps the existing message. A different timestamp creates a new message. Each new message starts its own thread.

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

Responses use the existing success, message, data and error envelope. Unknown fields and query overrides on the draft route are rejected. POST rejects cross-origin submissions (403), malformed input (400), payloads over 256 bytes (413), unsupported content types (415), unknown email IDs (404) and duplicate, unsafe or ineligible requests (409). Only TRIAGED or NEEDS_HUMAN_INPUT emails with a valid classification and no prior draft can generate one. An interrupted claim expires after five minutes. No regeneration or send endpoint is provided here.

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
