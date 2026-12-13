# Inbox Agent

Task 2 is a read-only mailbox foundation. It displays the latest 50 matching messages, supports sender and subject search, and checks Knowledge Brain connectivity over HTTP. There is no importer, model call, or delivery worker. An empty inbox is expected.

## Local setup

Use Node.js 24 or newer. From this directory in PowerShell, run `npm.cmd ci` on a fresh checkout, then `npm.cmd run dev`. Open [the inbox](http://127.0.0.1:3002/) or [the health check](http://127.0.0.1:3002/api/v1/health).

From the repository root, `.\.venv\Scripts\python.exe run.py` starts implemented services. Use `--only task2` for the inbox alone. The launcher reuses recognized running services.

The server reads the root `.env` with process variables taking priority. Use the existing `.env.example` for variable names. For local testing set `OFFLINE_MOCK_MODE=true`. Task 1 defaults to `http://localhost:8001`. The local dashboard listens on port 3002. Model variables are `CLAUDE_FAST_MODEL` and `CLAUDE_BALANCED_MODEL`. No API key is needed for this foundation. Never put secrets in public variables.

## Storage and health

The first request applies versioned Drizzle migrations and initializes eight disabled category records in the ignored `data/inbox.db`. The mailbox contains no seed email. After changing the schema, use `npm.cmd run db:generate` and review the SQL and metadata.

The health response returns HTTP 200 when the local inbox is available. If Task 1 is unreachable, the response reports `degraded` and `KB_UNAVAILABLE`. An invalid configuration or local database failure returns HTTP 503. The health probe shares a 1.5-second deadline across up to three attempts. Longer business-operation timeouts belong to the future retrieval client.

## Verification

Run `npm.cmd run typecheck`, `npm.cmd run lint`, `npm.cmd test`, and `npm.cmd run build`. Use `npm.cmd start` to serve the production build on the same port after stopping the development server. Vitest uses temporary in-memory SQLite databases and mocked HTTP responses.
