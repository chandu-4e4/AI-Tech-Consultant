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

The server reads the root `.env` with process variables taking priority. Use the existing `.env.example` for variable names. For local testing set `OFFLINE_MOCK_MODE=true`. Task 1 defaults to `http://localhost:8001`. The local dashboard listens on port 3002. Model variables are `CLAUDE_FAST_MODEL` and `CLAUDE_BALANCED_MODEL`. No API key is needed for this foundation. Never put secrets in public variables.

## Storage and health

The first request applies versioned Drizzle migrations and initializes eight disabled category records in the ignored `data/inbox.db`. The mailbox contains no seed email. After changing the schema, use `npm.cmd run db:generate` and review the SQL and metadata.

The health response returns HTTP 200 when the local inbox is available. If Task 1 is unreachable, the response reports `degraded` and `KB_UNAVAILABLE`. An invalid configuration or local database failure returns HTTP 503. The health probe shares a 1.5-second deadline across up to three attempts. Longer business-operation timeouts belong to the future retrieval client.

## Verification

Run `npm.cmd run typecheck`, `npm.cmd run lint`, `npm.cmd test`, and `npm.cmd run build`. Use `npm.cmd start` to serve the production build on the same port after stopping the development server. Vitest uses temporary file-backed and in-memory SQLite databases and mocked HTTP responses.
