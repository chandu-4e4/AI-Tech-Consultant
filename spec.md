# AI Tech Consultant — Master Specification (SDD)

**Document Version:** 1.0  
**Status:** Authoritative Master Specification  
**Primary Requirements Source:** [Business Labs_Assignment.pdf](references/Business%20Labs_Assignment.pdf)  
**Methodology Reference:** [Spec Driven Development.docx](references/Spec%20Driven%20Development.docx)

---

## 1. Document Control & SDD Principles

This specification is the **single source of truth** for building the **AI Tech Consultant** capstone project. No application code must contradict this document.

### 1.1 SDD Rules Applied
1. **Specification First, Code Second:** All schemas, API contracts, state workflows, model routing rules, and folder paths defined here must be implemented consistently across Tasks 1, 2, and 3.
2. **Authoritative Language:** Requirements using **must**, **must not**, and **required** are mandatory. Requirements using **should** are strongly recommended defaults.
3. **Strict Language & Boundary Isolation:**
   - **Task 1 (The Knowledge Brain):** Python only (`async`, full type hints, FastAPI, Pydantic v2).
   - **Task 2 (The Inbox Agent):** TypeScript only (`strict: true`, typed end-to-end, Next.js App Router + Node.js).
   - **Task 3 (Meeting to Scope of Work):** Python only (`async`, full type hints, FastAPI, Pydantic v2).
   - Languages **must not** be mixed inside any single task.
   - Tasks 2 and 3 **must** communicate with Task 1 exclusively over Task 1's HTTP REST API (or MCP wrapper over that API). Tasks 2 and 3 **must not** import Task 1 modules, copy Task 1 code, or read Task 1's database/vector store directly.
4. **No Unapproved Stack Changes:** Any deviation from locked technologies, schemas, or API routes requires updating this `spec.md` first.
5. **Phased Delivery:** Implementation must proceed phase by phase, verifying each phase's tests before moving to the next.
6. **Tooling, Authorship & Submission Compliance:**
   - **Approved tool transition:** Business Labs approved moving from Antigravity to Codex due to quota limits. Continue in Codex and preserve prior commits and end-to-end conversations from both tools.
   - **Commit Cadence:** Git commits **must** be meaningful and spread across the 4-day build window.
   - **Live Review & Hidden Test Readiness:** Every module must be cleanly structured so the author can explain it line by line and make a live change during the 30-minute review, and handle 10–30 unseen hidden test questions, emails, and transcripts safely.

---

## 2. Project Overview, Problem Statement & Target Users

### 2.1 Problem Statement
Software and service businesses face severe margin compression (projects that previously sold for \$2,000 now sell for ~\$200). Coding is no longer the bottleneck; the slow, expensive work is everything around engineering:
1. Mastering a changing product knowledge base (including UI screenshots).
2. Answering every customer email rapidly, accurately, and in the company's voice while tracking follow-ups.
3. Converting messy, multi-hour client discovery meetings into accurate scopes of work, developer hour estimates, and client-ready proposals—and managing scope creep across follow-up meetings.

### 2.2 Product Vision
Build a **reusable, multi-business AI Tech Consultant** composed of three connected services that run together with **one command**, get measurably better every week from human feedback, and can be reconfigured for any software/service company by swapping the knowledge source, voice profile, and rate card.

Default demonstration product configuration: **Brilliant Directories Solution Center** (`https://support.brilliantdirectories.com/support/sitemap.xml`).

### 2.3 Target Users & Roles

| Role | Description | Permitted Actions |
| :--- | :--- | :--- |
| **End User / Customer** | Asks product questions in chat or sends customer emails (simulated/ingested). | Submit chat queries, receive cited answers; send inbound emails. Must not access internal drafts, expert admin queues, or unapproved SOWs. |
| **Support / Consultant Human** | Reviews chatbot escalations, handles email drafts, and approves client SOWs. | Answer `OPEN` expert escalations; send/edit/rewrite email drafts; toggle/undo learned rules; revoke auto-send; review & approve SOWs and change orders. |
| **System Admin / Engineer** | Operates the platform, triggers syncs, runs evals, and configures model routing. | Configure help center source/voice/rate cards; trigger manual crawl/sync; inspect prompt versions, cost/latency telemetry, and eval suites. |

---

## 3. System Architecture & Cross-Task Contracts

### 3.1 High-Level Architecture

```
+-------------------------------------------------------------------------+
|                    ONE-COMMAND LAUNCHER (run.py)                        |
|   Starts Task 1 (:8001), Task 2 (:3002), Task 3 (:8003) + Health Check  |
+-------------------------------------------------------------------------+
        |                            |                            |
        v                            v                            v
+-------------------+     HTTP API    +-------------------+   HTTP API   +-------------------+
| TASK 1 (:8001)    |<----------------| TASK 2 (:3002)    |              | TASK 3 (:8003)    |
| Knowledge Brain   |     REST /      | Inbox Agent       |------------->| Meeting to SOW    |
| [Python/FastAPI]  |     OpenAPI     | [TypeScript/Next] |  (calls T1)  | [Python/FastAPI]  |
+-------------------+                 +-------------------+              +-------------------+
| - Polite Crawler  |                 | - Email Triage    |              | - Long Transcript |
| - Vision Captioner|                 | - KB Tool Caller  |              |   Chunker         |
| - Daily Sitemap   |                 | - Draft Writer    |              | - Consultant Qs   |
| - Hybrid RAG      |                 | - Diff & Learn    |              | - KB Tool Checker |
| - Expert Escalate |                 | - 20-Streak Gate  |              | - Dev Estimator   |
| - SQLite+Vec+FTS5 |                 | - SQLite (Drizzle)|              | - Proposal + Diff |
+-------------------+                 +-------------------+              +-------------------+
        |                                     |                                  |
        +-------------------------------------+----------------------------------+
                                              |
                                              v
                       Anthropic Claude API (Primary Center)
                       + Optional Benchmark Model (Eval Comparison)
```

### 3.2 Model Center, Routing & Prompt Versioning Policy
1. **Claude at the Center:** All core reasoning, vision understanding, drafting, tool calling, and multi-agent workflows **must** use Anthropic Claude models (configured via `.env`, never hardcoded to a single unchangeable string).
2. **Model Routing Matrix (Baseline — Justified by Evals):**
   - **Fast / Low-Cost Tier (`CLAUDE_FAST_MODEL`, default `claude-haiku-4-5`):** Intent classification, email triage/categorization, sitemap/HTML metadata extraction, transcript chunk summarization, simple FAQ drafting.
   - **Balanced / High-Reasoning Tier (`CLAUDE_BALANCED_MODEL`, default `claude-sonnet-4-5`):** Vision screenshot captioning, complex RAG synthesis, high-stakes email drafting (complaints, refunds, quotes), KB product-fit tool calling, developer hour estimation, scope diffing, and client proposal writing.
   - **Optional Deep / External Comparison Tier (`CLAUDE_DEEP_MODEL` / `EVAL_ALT_MODEL`):** Used in eval benchmarks to test whether higher reasoning cost/latency improves complex scope-diff or RAG accuracy.
   - **Mandatory Eval Justification:** Every model choice—including which Claude tier (`CLAUDE_FAST_MODEL` vs. `CLAUDE_BALANCED_MODEL`) handles each stage and any non-Claude model addition—**must** be justified with **20–30 evals per decision** measuring **quality, cost (USD & INR ₹), and speed (latency ms)**.
3. **Versioned Prompts:** Every LLM prompt **must** live in a dedicated versioned prompt registry (`prompts/<prompt_id>/v<N>.md` + JSON/YAML frontmatter) containing `prompt_id`, `version`, `model_tier`, `schema_name`, and `changelog`. Every run logs `prompt_id` and `prompt_version`.
4. **Structured Outputs:** All intermediate agent outputs and decision payloads **must** conform to strict JSON schemas (Pydantic v2 in Python, Zod in TypeScript). Invalid JSON triggers a schema-repair retry (max 2 retries) before failing safely.
5. **Measurable & Undoable Self-Improvement:**
   - All human feedback (Task 1 expert answers, Task 2 draft edit learnings, Task 3 SOW review preferences) **must** be stored as discrete versioned records with `is_active: boolean`, `created_at`, and `source_event_id`.
   - Any learned entry or rule **must** support immediate deactivation/rollback (`undo`) without code changes or database corruption.

### 3.3 Unified Port & Environment Contract

| Service | Port | Language | Base URL |
| :--- | :--- | :--- | :--- |
| Task 1 — Knowledge Brain | `8001` | Python 3.11 | `http://localhost:8001` |
| Task 2 — Inbox Agent | `3002` | TypeScript | `http://localhost:3002` |
| Task 3 — Meeting to SOW | `8003` | Python 3.11 | `http://localhost:8003` |

Required root `.env` variables (with `.env.example` committed, `.env` gitignored):
- `ANTHROPIC_API_KEY` (required for live Claude calls)
- `CLAUDE_FAST_MODEL=claude-haiku-4-5`
- `CLAUDE_BALANCED_MODEL=claude-sonnet-4-5`
- `EVAL_ALT_API_KEY` (optional, for non-Claude comparison benchmarks if used; Claude-tier comparison `CLAUDE_FAST_MODEL` vs `CLAUDE_BALANCED_MODEL` is always required)
- `EMBEDDING_PROVIDER` (`local` default via `fastembed` with deterministic TF-IDF/hash fallback in offline mode; zero extra paid API keys required beyond Anthropic)
- `TASK1_BASE_URL=http://localhost:8001`
- `TASK2_BASE_URL=http://localhost:3002`
- `TASK3_BASE_URL=http://localhost:8003`
- `KB_SITEMAP_URL=https://support.brilliantdirectories.com/support/sitemap.xml`
- `CRAWL_DELAY_SECONDS=0.5`
- `CRAWL_MAX_CONCURRENCY=2`
- `USD_TO_INR=85.0` (for standardized cost reporting in `EVALS.md` and UI)
- `OFFLINE_MOCK_MODE=false` (deterministic fallback mode for CI/unit tests without network/API keys)

### 3.4 Shared API Response Envelope
All JSON endpoints across Tasks 1, 2, and 3 **must** return a consistent envelope:
```json
{
  "success": true,
  "message": "Human-readable summary",
  "data": {},
  "error": null
}
```
On failure (`success: false`), `error` **must** be `{ "code": "<ERROR_CODE>", "details": "..." }` using standardized codes: `INVALID_INPUT`, `NOT_FOUND`, `APPROVAL_REQUIRED`, `INVALID_STATE_TRANSITION`, `KB_UNAVAILABLE`, `LLM_ERROR`, `SCHEMA_VALIDATION_FAILED`, `RATE_LIMITED`, `INTERNAL_ERROR`.

---

## 4. Locked Tech Stack & Repository Structure

### 4.1 Locked Technologies

| Component | Locked Choice |
| :--- | :--- |
| **Task 1 Backend & UI** | Python 3.11.9, FastAPI, Uvicorn, Pydantic v2, Jinja2 + pure HTML/CSS (server-rendered forms, zero JS/TS inside Task 1), `httpx`, `beautifulsoup4`, `lxml`, `apscheduler`, `anthropic`, `aiosqlite`, `numpy`, `fastembed` (local embeddings + SQLite vector BLOBs & FTS5), `pytest`, `pytest-asyncio`, `mypy` |
| **Task 2 Full-Stack App** | Node.js 24+, TypeScript (`strict: true`, `noUncheckedIndexedAccess: true`), Next.js (App Router), Tailwind CSS, `@anthropic-ai/sdk`, `zod`, `better-sqlite3` + `drizzle-orm`, `diff` (for deterministic draft diffing), `vitest` |
| **Task 3 Backend & UI** | Python 3.11.9, FastAPI, Uvicorn, Pydantic v2, Jinja2 + pure HTML/CSS (server-rendered forms, zero JS/TS inside Task 3), `httpx`, `anthropic`, `aiosqlite`, `pytest`, `pytest-asyncio`, `mypy` |
| **Root Orchestration** | `run.py` (Python stdlib subprocess supervisor; invokes `.venv` Python for Tasks 1 & 3 and `node` / `npm.cmd` on Windows for Task 2) |

### 4.2 Repository Folder Structure

```text
AI Tech Consultant/
├── .env.example
├── .gitignore
├── README.md                          # <= 1 page: what it does & 1-command run
├── DESIGN.md                          # 3-5 pages: problem, features chosen/dropped, diagram, models, failure modes
├── EVALS.md                           # 2-3 pages: >=20 cases/task, model comparisons, quality/cost/speed
├── AI_LOG.md                          # <= 1 page: 5 useful prompts + 1 rejected AI answer & why
├── spec.md                            # This authoritative specification
├── run.py                             # Single-command launcher for Task 1, Task 2, Task 3
├── references/                        # Assignment PDF & SDD reference
│
├── task1_knowledge_brain/
│   ├── pyproject.toml
│   ├── requirements.txt
│   ├── data/                          # SQLite DB (metadata, vector BLOBs, FTS5) & cached images
│   ├── prompts/                       # Versioned prompts (vision, rag_answer, query_rewrite)
│   ├── app/
│   │   ├── main.py                    # FastAPI entrypoint + lifespan scheduler
│   │   ├── config.py
│   │   ├── db/
│   │   │   ├── database.py            # aiosqlite connection & migrations
│   │   │   └── vector_store.py        # SQLite float32 NumPy cosine + FTS5 hybrid store
│   │   ├── models/                    # Pydantic schemas (API & structured LLM outputs)
│   │   ├── services/
│   │   │   ├── crawler.py             # Polite resumable crawler & sitemap parser
│   │   │   ├── sync_scheduler.py      # Daily incremental diff sync (ADDED/UPDATED/REMOVED)
│   │   │   ├── vision.py              # Claude multimodal screenshot analyzer
│   │   │   ├── rag.py                 # Hybrid retrieval, citation synthesis, honest unknown check
│   │   │   ├── escalation.py          # Human expert task queue & learned-knowledge ingestion
│   │   │   ├── llm_router.py          # Claude client, model routing, retry, cost/latency logging
│   │   │   └── mcp_server.py          # Optional MCP tool exposure wrapping internal services
│   │   ├── routes/                    # Thin HTTP route handlers
│   │   └── templates/                 # Simple, clear Jinja2 HTML screens (Chat, Escalations, Sync/Admin)
│   ├── evals/
│   │   ├── dataset.json               # >=20 eval cases (text, screenshot-only, removed, unanswerable)
│   │   └── run_evals.py
│   └── tests/
│
├── task2_inbox_agent/
│   ├── package.json
│   ├── tsconfig.json                  # strict: true
│   ├── drizzle.config.ts
│   ├── data/
│   │   ├── inbox.db                   # SQLite DB
│   │   └── seed_emails.json           # >=50 realistic customer emails
│   ├── prompts/                       # Versioned prompts (triage, draft_reply, extract_learning, judge)
│   ├── src/
│   │   ├── app/                       # Next.js App Router pages & API routes
│   │   │   ├── page.tsx               # Inbox queue, draft editor, autonomy dashboard
│   │   │   ├── followups/page.tsx     # Follow-up tracker screen
│   │   │   ├── learnings/page.tsx     # Learned rules & undo controls
│   │   │   └── api/                   # Thin Next.js API Route Handlers
│   │   ├── db/
│   │   │   ├── schema.ts              # Drizzle SQLite tables
│   │   │   └── index.ts
│   │   ├── lib/
│   │   │   ├── schemas.ts             # Zod schemas (end-to-end strict types)
│   │   │   ├── kbClient.ts            # Typed HTTP client calling Task 1 API ONLY
│   │   │   ├── claudeRouter.ts        # Anthropic TS SDK, routing, retries, cost/latency logs
│   │   │   ├── promptLoader.ts        # Versioned prompt loader
│   │   │   ├── triageService.ts       # Email classification + entity extraction
│   │   │   ├── draftService.ts        # Tool-calling KB lookup + voice-matched drafting
│   │   │   ├── learningService.ts     # Diff analysis, rule extraction, undo/rollback
│   │   │   └── autonomyService.ts     # 20-streak auto-send graduation & revocation logic
│   ├── evals/
│   │   ├── dataset.json               # >=20 eval cases across all email types + adversarial
│   │   └── runEvals.ts
│   └── tests/
│
└── task3_meeting_to_sow/
    ├── pyproject.toml
    ├── requirements.txt
    ├── data/
    │   ├── sow.db                     # SQLite DB
    │   └── transcripts/               # >=3 recorded role-play transcripts (incl. 1 follow-up)
    ├── prompts/                       # Versioned prompts per agent role
    ├── app/
    │   ├── main.py                    # FastAPI entrypoint
    │   ├── config.py
    │   ├── db/
    │   │   └── database.py            # aiosqlite schema & persistence
    │   ├── models/                    # Pydantic schemas for transcripts, SOW, tasks, diff, proposal
    │   ├── clients/
    │   │   └── kb_client.py           # Async httpx client calling Task 1 API ONLY
    │   ├── agents/
    │   │   ├── transcript_chunker.py  # Long-context chunking & requirement extraction
    │   │   ├── consultant_agent.py    # Senior consultant clarifying questions & risk flags
    │   │   ├── kb_checker_agent.py    # Calls Task 1 API to detect native settings vs custom code
    │   │   ├── estimator_agent.py     # Exact dev task breakdown & min/likely/max hour estimates
    │   │   ├── proposal_agent.py      # Generates SOW, task list & client-ready proposal
    │   │   └── scope_diff_agent.py    # Follow-up meeting diff (unchanged/modified/new/extra quote)
    │   ├── services/
    │   │   ├── pipeline.py            # Orchestrates agents + approval workflow
    │   │   └── llm_router.py          # Claude routing, retries, cost/latency logging
    │   ├── routes/                    # Thin HTTP route handlers
    │   └── templates/                 # Simple Jinja2 HTML screens (Upload, SOW Review, Diff, Approve)
    ├── evals/
    │   ├── dataset.json               # >=20 eval cases (extraction, KB-fit, estimates, scope-diff)
    │   └── run_evals.py
    └── tests/
```

---

## 5. Task 1 Specification — The Knowledge Brain (Python)

### Phase 2 validation amendment

Prioritize article paths in structured help centers and preserve linked hierarchy. Ignore promotional images. Recheck HTML and screenshot hashes even when lastmod is stable. Reuse unchanged captions. Enforce bounded overlapping chunks, bounded HTTP retries and explicit resume for failed pages. Respect robots.txt on every fetch and fail closed on uncertain permissions.
Require relevant cited evidence. Render only a safe Markdown subset. Mark mock UI, API and telemetry explicitly and count no mock API spend. Separate legacy unverified telemetry from new live usage. Score answers, citation precision, recall and escalation independently per isolated evaluation. Keep mock fixtures separate from live benchmarks.
Expose DELETE /api/v1/documents/{article_id} for soft removal of custom documents and purge their retrieval entries atomically.

#### Incremental sync lifecycle

Admin, REST and daily triggers share one managed sync per knowledge database. The admin form returns immediately. REST returns the existing diff fields plus job status and supports polling via GET /api/v1/crawl/jobs/{job_id}. POST /api/v1/sync/{job_id}/cancel pauses the active job. Commit progress after discovery and each page. Defer removals until a successful scan. On shutdown or restart, mark interrupted syncs PAUSED without clearing knowledge. A new sync rechecks the sitemap.

### 5.1 Functional Requirements
1. **Help Center Hierarchy & Configurable Business Soul:**
   - Parse the configured XML sitemap (`https://support.brilliantdirectories.com/support/sitemap.xml` by default).
   - Extract and preserve the 3-level hierarchy for every article: **Category (Section) → Folder (Topic) → Article** from page breadcrumbs/navigation, with graceful fallback to `"Uncategorized"` / `"General"` if an HTML page lacks explicit breadcrumbs.
   - Support custom knowledge documents (Markdown/text upload via API/UI) and a configurable **Brain Soul / Business Profile** (`brain_config`: company name, product scope, escalation rules, answer tone) so any software or service business can plug in its own help center and policies.
2. **Polite, Resumable Initial Crawl:**
   - Check `robots.txt` rules before crawling.
   - Enforce rate limiting: default `CRAWL_MAX_CONCURRENCY=2` and `CRAWL_DELAY_SECONDS=0.5` between requests per host, with exponential backoff + jitter on HTTP `429` or `5xx`.
   - Persist crawl progress per `crawl_job_id` and URL status (`PENDING`, `FETCHED`, `PROCESSED`, `FAILED`) in SQLite.
   - If stopped halfway (crash, SIGINT, timeout), resuming the job **must** continue from `PENDING`/`FAILED` URLs without re-downloading `PROCESSED` pages.
   - Process embedding and image captioning in configurable batches (default batch size `10`).
3. **Multimodal Image Understanding:**
   - Extract content `<img>` elements from article bodies (ignore tracking pixels, tiny icons `< 48x48`, and site-wide chrome/logos).
   - Resolve relative URLs, download images politely, and compute SHA-256 content hashes for deduplication.
   - Pass each unique screenshot + surrounding article context (title, section heading, alt text) to **Claude Vision** using a strict JSON schema (`ui_elements`, `menu_path`, `settings_shown`, `summary`, `visible_text`).
   - Store image descriptions linked to `article_id` and index them into the retrieval store so questions answered only inside screenshots retrieve both the article and the exact image description/URL.
4. **Daily Incremental Sync:**
   - Background scheduler (`APScheduler`) runs every 24 hours (plus manual `POST /api/v1/sync/trigger` endpoint).
   - Fetches `sitemap.xml` and compares `(url, lastmod)` and fetched HTML content hash against stored `articles`:
     - `ADDED`: New URL in sitemap → scrape, caption images, chunk, embed, insert.
     - `UPDATED`: Changed `lastmod` or content hash → re-scrape, update changed images, replace chunks/vectors atomically.
     - `UNCHANGED`: Skip scraping and LLM calls.
     - `REMOVED`: URL previously `ACTIVE` from sitemap but absent from current sitemap → in one atomic SQLite transaction, mark `status = 'REMOVED'`, delete its entries from `chunks_fts` and `article_chunks`, and exclude from all retrieval queries immediately.
5. **Grounded Chatbot & Honest Unknown Handling:**
   - Hybrid retrieval: combine NumPy cosine similarity over stored float32 embeddings + SQLite FTS5 keyword search (Reciprocal Rank Fusion) over active article chunks, image descriptions, and active expert-learned entries.
   - Rerank/synthesize answer with Claude using strict structured output: `answer`, `confidence` (`HIGH` | `MEDIUM` | `LOW` | `UNKNOWN`), `citations[]` (article title, URL, category, folder, snippet, image_urls), `answered` (boolean).
   - **Honesty Rule:** If top retrieval scores fall below configurable confidence threshold OR Claude determines the retrieved context does not answer the question, the API **must** return `answered: false`, `confidence: "UNKNOWN"`, explain honestly what is missing, and **must not** fabricate product settings or policies.
6. **Human Expert Escalation & Self-Evolving Memory:**
   - When `answered == false` (or when a human flags/corrects an answer directly in the chat screen), Task 1 automatically creates an `expert_tasks` record with status `OPEN`.
   - Human expert views `OPEN` tasks in the UI (or submits a correction inline from Chat), provides an authoritative answer, and marks it `RESOLVED`.
   - Resolving the task creates a versioned `expert_knowledge` entry (`is_active = true`), embeds it into the SQLite vector + FTS5 index, and makes it immediately retrievable on the next question.
   - An expert or admin can deactivate/undo (`POST /api/v1/escalations/{id}/undo`) any learned entry if it proves wrong or outdated.

### 5.2 Task 1 Database Schemas (`task1_knowledge_brain/data/knowledge_brain.db`)

- **`crawl_jobs`**
  - `id` (TEXT PK, UUID)
  - `sitemap_url` (TEXT NOT NULL)
  - `job_type` (TEXT: `FULL_CRAWL` | `DAILY_SYNC`)
  - `status` (TEXT: `RUNNING` | `PAUSED` | `COMPLETED` | `FAILED`)
  - `total_urls` (INTEGER DEFAULT 0)
  - `processed_urls` (INTEGER DEFAULT 0)
  - `added_count` (INTEGER DEFAULT 0)
  - `updated_count` (INTEGER DEFAULT 0)
  - `removed_count` (INTEGER DEFAULT 0)
  - `error_message` (TEXT NULL)
  - `started_at` (TEXT ISO-8601)
  - `finished_at` (TEXT ISO-8601 NULL)

- **`crawl_pages`** (resumability checkpoint)
  - `id` (INTEGER PK AUTOINCREMENT)
  - `job_id` (TEXT FK → `crawl_jobs.id`)
  - `url` (TEXT NOT NULL)
  - `lastmod` (TEXT NULL)
  - `status` (TEXT: `PENDING` | `FETCHED` | `PROCESSED` | `FAILED`)
  - `retry_count` (INTEGER DEFAULT 0)
  - `last_error` (TEXT NULL)
  - `updated_at` (TEXT ISO-8601)
  - UNIQUE(`job_id`, `url`)

- **`articles`**
  - `id` (TEXT PK, deterministic hash of URL)
  - `url` (TEXT UNIQUE NOT NULL)
  - `source_type` (TEXT: `SITEMAP` | `CUSTOM_DOC`)
  - `title` (TEXT NOT NULL)
  - `category` (TEXT NOT NULL)
  - `folder` (TEXT NOT NULL)
  - `raw_html` (TEXT)
  - `clean_markdown` (TEXT NOT NULL)
  - `content_hash` (TEXT NOT NULL)
  - `sitemap_lastmod` (TEXT NULL)
  - `status` (TEXT: `ACTIVE` | `REMOVED`)
  - `created_at` (TEXT ISO-8601)
  - `updated_at` (TEXT ISO-8601)
  - `removed_at` (TEXT NULL)

- **`article_images`**
  - `id` (TEXT PK, UUID)
  - `article_id` (TEXT FK → `articles.id`)
  - `image_url` (TEXT NOT NULL)
  - `image_hash` (TEXT NOT NULL)
  - `local_path` (TEXT NOT NULL)
  - `alt_text` (TEXT DEFAULT '')
  - `caption_json` (TEXT NOT NULL — JSON: `summary`, `menu_path`, `ui_elements`, `settings_shown`, `visible_text`)
  - `prompt_version` (TEXT NOT NULL)
  - `status` (TEXT: `ACTIVE` | `REMOVED`)
  - `created_at` (TEXT ISO-8601)

- **`article_chunks`** (plus virtual FTS5 table `chunks_fts` in the same SQLite DB)
  - `id` (TEXT PK)
  - `source_kind` (TEXT: `ARTICLE_TEXT` | `IMAGE_CAPTION` | `EXPERT_KNOWLEDGE`)
  - `article_id` (TEXT NULL)
  - `expert_knowledge_id` (TEXT NULL)
  - `chunk_index` (INTEGER NOT NULL)
  - `content` (TEXT NOT NULL)
  - `embedding_blob` (BLOB NOT NULL — float32 vector)
  - `metadata_json` (TEXT NOT NULL)
  - `status` (TEXT: `ACTIVE` | `REMOVED`)

- **`brain_config`** (business soul / persona configuration)
  - `key` (TEXT PK: `company_name` | `product_name` | `soul_instructions` | `escalation_threshold`)
  - `value` (TEXT NOT NULL)
  - `updated_at` (TEXT ISO-8601)

- **`expert_tasks`**
  - `id` (TEXT PK, e.g. `EXP-2026-0001`)
  - `question` (TEXT NOT NULL)
  - `caller_service` (TEXT: `UI` | `TASK2_INBOX` | `TASK3_SOW` | `API`)
  - `context_json` (TEXT NULL)
  - `status` (TEXT: `OPEN` | `RESOLVED` | `DISMISSED`)
  - `expert_answer` (TEXT NULL)
  - `answered_by` (TEXT NULL)
  - `created_at` (TEXT ISO-8601)
  - `resolved_at` (TEXT NULL)

- **`expert_knowledge`** (self-evolving memory, undoable)
  - `id` (TEXT PK, UUID)
  - `task_id` (TEXT FK → `expert_tasks.id`)
  - `question` (TEXT NOT NULL)
  - `answer` (TEXT NOT NULL)
  - `version` (INTEGER DEFAULT 1)
  - `is_active` (INTEGER DEFAULT 1)
  - `created_at` (TEXT ISO-8601)
  - `deactivated_at` (TEXT NULL)

- **`llm_telemetry`** (shared schema pattern across Tasks 1, 2, 3)
  - `id` (TEXT PK)
  - `operation` (TEXT)
  - `model` (TEXT)
  - `prompt_id` (TEXT)
  - `prompt_version` (TEXT)
  - `input_tokens` (INTEGER)
  - `output_tokens` (INTEGER)
  - `cost_usd` (REAL)
  - `cost_inr` (REAL)
  - `latency_ms` (INTEGER)
  - `success` (INTEGER)
  - `created_at` (TEXT ISO-8601)

### 5.3 Task 1 API Endpoints (Documented via OpenAPI `/docs`)

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Service health, active article/image/expert counts, last sync status. |
| `POST` | `/api/v1/crawl/start` | Start or resume a polite full crawl (`sitemap_url`, `resume_job_id`). |
| `GET` | `/api/v1/crawl/jobs/{job_id}` | Get live crawl/sync progress and errors. |
| `POST` | `/api/v1/sync/trigger` | Run incremental sitemap diff sync (`ADDED` / `UPDATED` / `REMOVED`). |
| `POST` | `/api/v1/documents` | Ingest a custom knowledge base document (Markdown/text + category/folder). |
| `POST` | `/api/v1/search` | Hybrid retrieval returning ranked chunks, images, and metadata (used by Tasks 2 & 3). |
| `POST` | `/api/v1/ask` | Grounded Q&A with citations, image references, `answered` flag, and auto-escalation. |
| `GET` | `/api/v1/articles` | List/filter active articles by `category`, `folder`, `status`, or query. |
| `GET` | `/api/v1/articles/{article_id}` | Full article detail, markdown, and captioned images. |
| `GET` | `/api/v1/escalations` | List expert escalation tasks (filter by `OPEN` / `RESOLVED`). |
| `POST` | `/api/v1/escalations/{task_id}/resolve` | Human expert submits answer → saved & indexed into memory. |
| `POST` | `/api/v1/escalations/{task_id}/undo` | Deactivate learned expert knowledge & remove from retrieval index. |
| `GET` | `/api/v1/metrics` | Cost, latency, model usage, and prompt version telemetry summary. |
| `POST` | `/mcp` (or stdio MCP script) | MCP server endpoint exposing `search_knowledge_base`, `ask_knowledge_brain`, and `create_escalation`. |

Standard envelope and error codes follow Section 3.4 across all endpoints.

### 5.4 Task 1 User Screens (Pure Jinja2 HTML/CSS)
1. **Ask the Brain (`/`):** Clean chat interface showing grounded answers, expandable source article cards, linked screenshot thumbnails + captions, an honest "Escalate to Human Expert" badge when unknown, and an inline **"Teach / Correct Answer"** form so users can teach the brain directly in chat.
2. **Expert Queue (`/escalations`):** Simple table of `OPEN` questions where a non-technical team member types an answer, submits it into memory, and can undo/deactivate previous learned answers.
3. **Sync & Sources (`/admin`):** Sitemap URL & Brain Soul config, Crawl/Sync trigger, live job progress status, article counts (Active/Removed/Images), custom doc upload, and cost/latency stats.

---

## 6. Task 2 Specification — The Inbox Agent (TypeScript)

### 6.1 Functional Requirements
1. **Strict End-to-End TypeScript:**
   - `tsconfig.json` must enable `"strict": true` and `"noUncheckedIndexedAccess": true`.
   - All API payloads, DB entities, and Claude tool/structured outputs must share Zod-validated TypeScript types.
2. **Email Dataset & Ingestion:**
   - Include a seed dataset (`data/seed_emails.json`) of **at least 50 realistic customer emails** spanning all categories: `how_to`, `new_project`, `refund`, `complaint`, `quote`, `follow_up`, `bug_report`, and `other` (including edge cases: angry tone, multi-question emails, ambiguous requests, out-of-scope questions, and prompt-injection attempts inside email bodies).
   - UI and API must allow importing/submitting new unseen customer emails at runtime (for live demo and hidden test cases).
3. **Triage & Knowledge Lookup via Task 1 API:**
   - Triage agent (`claude-haiku`) classifies `category`, `urgency` (`LOW` | `MEDIUM` | `HIGH` | `CRITICAL`), `sentiment` (`POSITIVE` | `NEUTRAL` | `FRUSTRATED` | `ANGRY`), `requires_kb_lookup`, `requires_followup`, and `detected_injection_risk`.
   - Draft agent (`claude-sonnet` or routed tier) uses **Claude tool calling** (`lookup_knowledge_base`, `ask_knowledge_brain`) which executes HTTP calls to **Task 1's API** (`POST /api/v1/search` and `POST /api/v1/ask`).
   - **Graceful Fallback:** If Task 1 is unreachable or returns `answered: false`, the draft agent **must** surface a visible warning banner (`KB_GAP` or `KB_OFFLINE`), draft a polite holding/clarification reply or mark `NEEDS_HUMAN_INPUT`, and **must not** invent product claims.
4. **Company Voice & Draft Lifecycle:**
   - Configurable `voice_profile` (company name, tone guidelines, sign-off, refund/escalation policy).
   - Fixed email workflow state machine:
     ```text
     RECEIVED → TRIAGED → (DRAFT_READY | NEEDS_HUMAN_INPUT) → (SENT_UNCHANGED | EDITED_AND_SENT | REWRITTEN_AND_SENT | AUTO_SENT) → (FOLLOW_UP_PENDING | CLOSED)
     ```
     When a follow-up in `follow_ups` is marked `DONE` via `PATCH /api/v1/followups/[id]`, the linked email transitions `FOLLOW_UP_PENDING → CLOSED`. Invalid state transitions must be rejected with `INVALID_STATE_TRANSITION`.
5. **Learning from Every Human Action (Measurable, Undoable & Regression-Checked):**
   - **Human Sends Unchanged (`SENT_UNCHANGED`):** Increments `consecutive_unchanged_count` for that `email_category`; logs positive reinforcement example.
   - **Human Edits Draft (`EDITED_AND_SENT`):** Computes deterministic text diff (`diff` library) between `original_draft` and `final_sent_text`; Claude extracts structured style/fact correction rule(s) into `learning_memories` (`rule_summary`, `category`, `before_snippet`, `after_snippet`, `is_active: true`); resets `consecutive_unchanged_count` to `0`.
   - **Human Rewrites Own (`REWRITTEN_AND_SENT`):** Extracts preferred structure/tone & factual gaps from the human's full rewrite into `learning_memories`; resets `consecutive_unchanged_count` to `0`.
   - **Proving Quality Improves (Not Regresses):** Track rolling **Unchanged Acceptance Rate (%)**, **Mean Edit Distance Ratio**, and **LLM Judge Quality Score** over time per category. Running the golden eval slice before/after new learnings surfaces regressions; any `learning_memories` entry can be undone (`POST /api/v1/learnings/[id]/undo`) so subsequent drafts stop using it immediately.
6. **20-Draft Auto-Send Graduation & Revocation Policy:**
   - **Definition of "same kind":** Exact match on normalized `email_category` enum (`how_to`, `new_project`, `refund`, `complaint`, `quote`, `follow_up`, `bug_report`, `other`).
   - **Definition of "without changing":** Normalized diff distance `=== 0` (comparing `original_draft` vs `final_sent_text` after trimming trailing whitespace and standard signature block). Any non-zero word/sentence change counts as an edit.
   - **Graduation Trigger:** When `consecutive_unchanged_count >= 20` for a category, `auto_send_enabled` becomes `true` (logged in `autonomy_events`). From then on, incoming emails in that category with `confidence === "HIGH"` and `detected_injection_risk === false` and `KB answered !== false` transition automatically to `AUTO_SENT` (unless paused/revoked).
   - **Quality-Drop Revocation:** `auto_send_enabled` is immediately revoked (`false`) and `consecutive_unchanged_count` reset to `0` if ANY of the following occurs:
     1. A human marks an `AUTO_SENT` email as `BAD` / `FLAGGED` in post-send audit.
     2. An automated quality-judge eval on a sampled/audited `AUTO_SENT` reply scores below `0.80` (4/5) on accuracy or tone.
     3. A customer replies within the thread expressing dissatisfaction/re-opening the issue, or a human manually disables auto-send for that category.
7. **Follow-Up Memory:**
   - Automatically creates `follow_ups` reminders for quotes, new project proposals, unresolved bugs, or explicit "check back next week" promises, with due date and one-click completion.

#### Phase 3.2 ingestion contract

New mail enters RECEIVED only. Manual POST /api/v1/emails and POST /api/v1/emails/import share the five required fields sender_name, sender_email, subject, body, received_at (ISO 8601 with offset). Accept UTF-8 JSON arrays or CSV files, at most 2 MiB and 500 records. Return imported, duplicate and invalid counts with row-level issues. POST /api/v1/emails/seed reads the locally prepared data/seed_emails.json through the same validation. Use a deterministic email primary key for retries. List and detail views are read-only. Classifying, drafting and sending are outside this increment.

#### Phase 3.3 explicit triage

Only POST /api/v1/emails/{id}/process and POST /api/v1/emails/process-pending initiate processing. Claim RECEIVED mail via email_triage (email_id primary key, owner, expires_at, result_json) with at most two concurrent claims per database and ten emails per batch. A successful classification ends at TRIAGED. Uncertain, unsafe or failed processing advances through TRIAGED to NEEDS_HUMAN_INPUT within one transaction. Store classification, evidence provenance and review reason. Never draft, send or create expert tasks here. Fast Claude handles classification and balanced Claude selects a read-only Knowledge Brain tool. In offline mode use deterministic decisions and require an offline Task 1 before asking. Report estimated live costs from API usage, with unpriced models explicitly marked.

### 6.2 Task 2 Database Schemas (`task2_inbox_agent/data/inbox.db` via Drizzle ORM)

- **`emails`**
  - `id` (TEXT PK, e.g. `EML-0001`)
  - `thread_id` (TEXT NOT NULL)
  - `sender_name` (TEXT NOT NULL)
  - `sender_email` (TEXT NOT NULL)
  - `subject` (TEXT NOT NULL)
  - `body` (TEXT NOT NULL)
  - `category` (TEXT NULL)
  - `urgency` (TEXT NULL)
  - `sentiment` (TEXT NULL)
  - `status` (TEXT NOT NULL)
  - `kb_citations_json` (TEXT NULL)
  - `kb_gap_flagged` (INTEGER DEFAULT 0)
  - `injection_risk` (INTEGER DEFAULT 0)
  - `received_at` (TEXT ISO-8601)

- **`drafts`**
  - `id` (TEXT PK, UUID)
  - `email_id` (TEXT FK → `emails.id`)
  - `original_draft` (TEXT NOT NULL)
  - `final_sent_text` (TEXT NULL)
  - `human_action` (TEXT NULL: `SENT_UNCHANGED` | `EDITED` | `REWRITTEN` | `AUTO_SENT`)
  - `edit_distance_ratio` (REAL NULL)
  - `confidence` (TEXT: `HIGH` | `MEDIUM` | `LOW`)
  - `model_used` (TEXT NOT NULL)
  - `prompt_version` (TEXT NOT NULL)
  - `learning_ids_used_json` (TEXT NOT NULL DEFAULT `'[]'`)
  - `audit_status` (TEXT DEFAULT `'UNAUDITED'`: `UNAUDITED` | `GOOD` | `FLAGGED_BAD`)
  - `created_at` (TEXT ISO-8601)
  - `sent_at` (TEXT NULL)

- **`learning_memories`**
  - `id` (TEXT PK, UUID)
  - `category` (TEXT NOT NULL)
  - `source_draft_id` (TEXT FK → `drafts.id`)
  - `rule_summary` (TEXT NOT NULL)
  - `before_snippet` (TEXT NOT NULL)
  - `after_snippet` (TEXT NOT NULL)
  - `version` (INTEGER DEFAULT 1)
  - `is_active` (INTEGER DEFAULT 1)
  - `created_at` (TEXT ISO-8601)
  - `deactivated_at` (TEXT NULL)

- **`category_autonomy`**
  - `category` (TEXT PK)
  - `consecutive_unchanged_count` (INTEGER DEFAULT 0)
  - `total_sent` (INTEGER DEFAULT 0)
  - `total_edited` (INTEGER DEFAULT 0)
  - `auto_send_enabled` (INTEGER DEFAULT 0)
  - `last_revoked_reason` (TEXT NULL)
  - `updated_at` (TEXT ISO-8601)

- **`autonomy_events`**
  - `id` (TEXT PK)
  - `category` (TEXT NOT NULL)
  - `event_type` (TEXT: `STREAK_INCREMENT` | `STREAK_RESET` | `GRADUATED` | `REVOKED`)
  - `reason` (TEXT NOT NULL)
  - `created_at` (TEXT ISO-8601)

- **`follow_ups`**
  - `id` (TEXT PK)
  - `email_id` (TEXT FK → `emails.id`)
  - `customer_email` (TEXT NOT NULL)
  - `reason` (TEXT NOT NULL)
  - `due_at` (TEXT ISO-8601)
  - `status` (TEXT: `PENDING` | `DONE` | `SNOOZED`)

- **`llm_telemetry`** (same structure as Task 1 for unified cost/latency eval reporting).

### 6.3 Task 2 API Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Health check + Task 1 connectivity check. |
| `POST` | `/api/v1/emails/seed` | Load the ≥50 seed emails into inbox (idempotent). |
| `POST` | `/api/v1/emails` | Ingest a new customer email, triage it, call Task 1 API, generate draft (or auto-send if graduated). |
| `GET` | `/api/v1/emails` | List emails with status/category/urgency filters. |
| `GET` | `/api/v1/emails/[id]` | Email detail, active draft, KB citations, and diff history. |
| `POST` | `/api/v1/emails/[id]/send` | Submit human decision (`action`: `SENT_UNCHANGED` \| `EDITED` \| `REWRITTEN`, `final_sent_text`), trigger learning extraction & update 20-streak counter. |
| `POST` | `/api/v1/emails/[id]/audit` | Flag an `AUTO_SENT` email as `GOOD` or `FLAGGED_BAD` (triggers immediate revocation if `FLAGGED_BAD`). |
| `GET` | `/api/v1/autonomy` | View per-category 20-streak progress, auto-send status, and audit log. |
| `POST` | `/api/v1/autonomy/[category]/revoke` | Manually revoke auto-send for a category. |
| `GET` | `/api/v1/learnings` | List extracted learning rules by category. |
| `POST` | `/api/v1/learnings/[id]/undo` | Deactivate/reactivate a learned rule. |
| `GET` | `/api/v1/followups` | List pending/completed follow-ups. |
| `PATCH` | `/api/v1/followups/[id]` | Mark follow-up `DONE` or update due date. |
| `GET` | `/api/v1/metrics` | Accuracy/edit-rate over time, cost, latency, and model routing stats. |

### 6.4 Task 2 User Screens (Next.js App Router)
1. **Smart Inbox (`/`):** Split view with email queue on the left (category, urgency, status badges, 20-streak progress pills) and draft workspace on the right (customer email, Task 1 KB citations, editable draft, 1-click **Send As-Is**, **Save Edit & Send**, or **Write Own**, plus **New Email** simulator modal).
2. **Autonomy & Learnings (`/learnings`):** Visual 0/20 streak progress bars per email category, auto-send badges, audit flags for `AUTO_SENT` replies, and toggleable/undoable learning rules extracted from human edits.
3. **Follow-Ups (`/followups`):** Clean checklist of customers awaiting follow-up with due dates and one-click completion.

---

## 7. Task 3 Specification — Meeting to Scope of Work (Python)

### 7.1 Functional Requirements
1. **Multi-Agent Architecture (Single Responsibility per Agent):**
   Each agent has a clearly bounded input/output Pydantic schema and one job:
   - **Agent 1 — `TranscriptChunkerAgent`:** Splits long transcripts (e.g., 60–90 min meetings, 15,000+ tokens) into overlapping speaker-aware chunks, extracts structured requirement statements, client quotes, decisions, and constraints with exact line/timestamp citations so no middle-of-transcript requirement is lost.
   - **Agent 2 — `ConsultantDiscoveryAgent`:** Reviews extracted requirements to identify vague statements (e.g., *"make the search better"*), hidden dependencies, and business risks; generates **Senior Consultant Clarifying Questions** grouped by priority.
   - **Agent 3 — `KBFitCheckerAgent`:** Uses **Claude tool calling** (`search_knowledge_base`, `ask_knowledge_brain`, backed by **Task 1's HTTP API** `POST /api/v1/search` and `POST /api/v1/ask`) for every requirement to classify implementation path:
     - `NATIVE_SETTING`: Product already supports this via built-in setting/config (must cite exact Task 1 article URL + relevant screenshot caption).
     - `CONFIG_PLUS_MINOR_WORK`: Achievable mostly via native settings + minor CSS/template adjustments.
     - `CUSTOM_CODE`: Not supported natively; requires custom engineering.
     - `NEEDS_CLARIFICATION`: Insufficient info or Task 1 returned unknown.
   - **Agent 4 — `DeveloperEstimatorAgent`:** Converts every requirement into concrete, developer-ready technical tasks with role (`Frontend`, `Backend`, `Config/Admin`, `QA`), complexity (`S`, `M`, `L`, `XL`), optimistic/likely/pessimistic hour estimates, assumptions, and dependencies—explicitly showing lower hours for `NATIVE_SETTING` vs `CUSTOM_CODE`.
   - **Agent 5 — `ProposalWriterAgent`:** Synthesizes three client/team deliverables using a configurable hourly rate card:
     1. **Scope of Work (SOW):** Objectives, In-Scope items, Out-of-Scope exclusions, Assumptions, Acceptance Criteria.
     2. **Developer Task List & Hour Estimates:** Structured table grouped by milestone/phase.
     3. **Client-Ready Proposal:** Executive summary, recommended native-setting cost savings highlight, timeline, pricing summary, and next steps.
   - **Agent 6 — `ScopeDiffAgent` (Follow-Up Meeting Handler):** Accepts an existing baseline project (`project_id` + prior approved SOW) and a new follow-up meeting transcript. Never discards the original scope; instead compares item-by-item and produces:
     - `UNCHANGED`: Items carrying forward as originally agreed.
     - `MODIFIED`: Existing items whose requirements or hours changed (before vs. after + hour delta).
     - `NEW_IN_SCOPE`: Minor clarifications/additions absorbed into current milestone.
     - `OUT_OF_SCOPE_EXTRA_QUOTE`: New client requests outside the original agreed scope, itemized as a **Change Order (Extra Quote)** with separate hours & cost.
     - `REMOVED`: Items dropped by the client.
2. **Human Approval Gate:**
   - Unified `projects.status` and `sow_versions.status` lifecycle:
     ```text
     TRANSCRIPT_UPLOADED → PROCESSING → REVIEW_PENDING → CHANGES_REQUESTED → APPROVED
     ```
     (`FAILED` allowed from `PROCESSING` on unrecoverable error).
   - Nothing may enter `APPROVED` / client-exportable state until a human clicks **Approve** in the UI (or calls the approve endpoint). Exporting before `APPROVED` **must** return HTTP `403` (`APPROVAL_REQUIRED`). Human feedback/corrections are stored in `sow_learnings` (`is_active`, undoable) and generate a new `sow_version` (`version_number + 1`) incorporating the active feedback.
3. **Role-Played Meeting Transcript Dataset (External Recording Dependency):**
   - Store **at least 3 recorded, transcribed client meetings** in `task3_meeting_to_sow/data/transcripts/` (along with metadata: participants, recording reference/duration):
     - `meeting_01_initial_directory_build.txt` (initial discovery call)
     - `meeting_02_followup_scope_change.txt` (follow-up meeting modifying and adding out-of-scope requests to Meeting 01)
     - `meeting_03_saas_migration_consulting.txt` (distinct client scenario)
   - **Human Dependency Note:** While development/tests can run against fixture transcripts, the final submission **requires** the student to genuinely role-play, record (audio/video), and transcribe at least 3 meetings with a friend (including 1 follow-up changing the first).

### 7.2 Task 3 Database Schemas (`task3_meeting_to_sow/data/sow.db`)

- **`projects`**
  - `id` (TEXT PK, e.g. `PRJ-2026-001`)
  - `client_name` (TEXT NOT NULL)
  - `project_title` (TEXT NOT NULL)
  - `hourly_rate_usd` (REAL DEFAULT 50.0)
  - `current_version` (INTEGER DEFAULT 1)
  - `status` (TEXT: `TRANSCRIPT_UPLOADED` | `PROCESSING` | `REVIEW_PENDING` | `CHANGES_REQUESTED` | `APPROVED` | `FAILED`)
  - `created_at` (TEXT ISO-8601)
  - `updated_at` (TEXT ISO-8601)

- **`transcripts`**
  - `id` (TEXT PK, UUID)
  - `project_id` (TEXT FK → `projects.id`)
  - `meeting_number` (INTEGER NOT NULL)
  - `meeting_title` (TEXT NOT NULL)
  - `raw_text` (TEXT NOT NULL)
  - `token_estimate` (INTEGER NOT NULL)
  - `is_followup` (INTEGER DEFAULT 0)
  - `created_at` (TEXT ISO-8601)

- **`sow_versions`**
  - `id` (TEXT PK, UUID)
  - `project_id` (TEXT FK → `projects.id`)
  - `transcript_id` (TEXT FK → `transcripts.id`)
  - `version_number` (INTEGER NOT NULL)
  - `status` (TEXT: `PROCESSING` | `REVIEW_PENDING` | `CHANGES_REQUESTED` | `APPROVED` | `FAILED`)
  - `clarifying_questions_json` (TEXT NOT NULL)
  - `requirements_json` (TEXT NOT NULL — includes KB fit classification & Task 1 citations)
  - `sow_document_json` (TEXT NOT NULL)
  - `task_estimates_json` (TEXT NOT NULL)
  - `proposal_markdown` (TEXT NOT NULL)
  - `scope_diff_json` (TEXT NULL — populated for follow-up versions)
  - `total_hours_likely` (REAL NOT NULL)
  - `native_savings_hours_estimated` (REAL DEFAULT 0)
  - `approved_by` (TEXT NULL)
  - `approved_at` (TEXT NULL)
  - `created_at` (TEXT ISO-8601)

- **`sow_learnings`** (human review feedback, undoable)
  - `id` (TEXT PK)
  - `project_id` (TEXT NULL)
  - `feedback_note` (TEXT NOT NULL)
  - `rule_category` (TEXT: `ESTIMATION` | `WORDING` | `KB_CHECK` | `OUT_OF_SCOPE`)
  - `is_active` (INTEGER DEFAULT 1)
  - `created_at` (TEXT ISO-8601)

- **`llm_telemetry`** (same structure as Tasks 1 & 2).

### 7.3 Task 3 API Endpoints

| Method | Path | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/v1/health` | Health check + Task 1 API reachability check. |
| `POST` | `/api/v1/projects` | Create a new client project from **one or more** initial meeting transcripts and run the multi-agent SOW pipeline. |
| `GET` | `/api/v1/projects` | List all projects and latest SOW version status. |
| `GET` | `/api/v1/projects/{project_id}` | Get project details, all versions, deliverables, and diff history. |
| `POST` | `/api/v1/projects/{project_id}/followup` | Upload a follow-up meeting transcript → runs `ScopeDiffAgent` against baseline version. |
| `POST` | `/api/v1/projects/{project_id}/versions/{version_id}/approve` | Human approval gate unlocking Client-Ready Proposal export. |
| `GET` | `/api/v1/projects/{project_id}/versions/{version_id}/export` | Export client-ready SOW & Proposal Markdown (enforces `status == APPROVED`; else HTTP `403 APPROVAL_REQUIRED`). |
| `POST` | `/api/v1/projects/{project_id}/versions/{version_id}/request-changes` | Submit human feedback → stores `sow_learnings` & creates new SOW version (`version_number + 1`). |
| `POST` | `/api/v1/learnings/{learning_id}/undo` | Deactivate a SOW learning rule. |
| `GET` | `/api/v1/metrics` | Cost, latency, agent breakdown, and prompt versions. |

### 7.4 Task 3 User Screens (Jinja2 HTML/CSS)
1. **Projects & Meeting Upload (`/`)**: List of client projects, button to create project from transcript (or load one of the 3 role-played transcripts), and status badges (`REVIEW_PENDING` / `APPROVED`).
2. **SOW Workbench (`/projects/{id}`)**: Clean tabbed view for non-technical consultants showing:
   - **Clarifying Questions** (senior consultant checklist)
   - **Native Settings vs Custom Code** (side-by-side table with Task 1 KB citations showing money saved)
   - **Developer Task List & Hours**
   - **Scope of Work & Client Proposal** (locked with "Pending Human Approval" watermark until approved)
   - **Scope Diff & Change Order** (color-coded `UNCHANGED` / `MODIFIED` / `NEW` / `EXTRA QUOTE` when follow-up meeting exists)

---

## 8. UI/UX, Security, Error Handling & Fallback Requirements

### 8.1 UI/UX Principles
- **Simple, Clear Screens:** Designed for a non-technical agency founder or support lead—no raw JSON dumps in primary views, clear status badges, and explicit human-action buttons.
- **Responsive & Accessible:** Clean layout across desktop and tablet; visible loading, empty, error, and degraded-mode banners.

### 8.2 Error Handling & Fallback Behavior
1. **API Timeout / Task 1 Offline:** Tasks 2 and 3 must wrap Task 1 HTTP calls with a 10s timeout + 2 retries. If Task 1 is unreachable, Tasks 2 and 3 **must not** crash with HTTP 500; they must return a structured `KB_UNAVAILABLE` warning in the UI/payload and pause auto-send/flag KB checks as `UNVERIFIED`.
2. **LLM Rate Limits / Malformed JSON:** All LLM routers must implement exponential backoff on `429`/`529`/`5xx`, enforce strict JSON schema validation, attempt up to 2 schema-repair prompts, and log failures cleanly.
3. **Offline Deterministic Test Mode (`OFFLINE_MOCK_MODE=true`):** Enables full unit/integration test suites in CI or offline machines using deterministic mock responses without hitting paid external APIs.
4. **Prompt Injection Defense:** Customer emails (Task 2) and meeting transcripts (Task 3) are untrusted user input. System prompts must explicitly delimit untrusted text in XML tags (`<customer_email>`, `<transcript>`), never allow untrusted text to override system policies or auto-send gates, and flag suspected injection attempts for mandatory human review.

### 8.3 Security Requirements
- Secrets (`ANTHROPIC_API_KEY`, etc.) must live only in `.env` and never appear in frontend HTML/JS bundles, logs, or committed files.
- Validate all uploaded files/transcripts (size limits, UTF-8 text checks, URL scheme validation allowing only `http`/`https`).
- Sanitize rendered HTML/Markdown in Jinja2 and React/Next.js to prevent XSS from scraped articles or customer emails.

---

## 9. Evaluation, Testing & Deliverable Requirements

### 9.1 Eval Suites (Mandatory for `EVALS.md` & Rubric Part 5)
Each task must have an automated eval script and `dataset.json` with **at least 20 test cases** (plus hidden-test resilience):
1. **Task 1 Evals (`>= 20` cases):**
   - Text-only KB questions (10 cases)
   - Screenshot-only questions where answer exists only in image (5 cases)
   - Unanswerable / out-of-scope questions verifying honest `"I don't know"` + escalation creation (3 cases)
   - Removed-article verification confirming deleted pages do not appear (2 cases)
   - Compare **at least 2 models** (e.g., `claude-haiku` vs `claude-sonnet`, plus optional non-Claude baseline) on **Answer Accuracy, Citation Recall, Cost (USD & ₹), and Latency (ms)**.
2. **Task 2 Evals (`>= 20` cases):**
   - Triage accuracy across all 8 categories (8 cases)
   - Grounded draft quality using Task 1 API (6 cases)
   - Before-vs-after human-feedback learning improvement test (3 cases)
   - 20-streak graduation, revocation on quality drop, and prompt-injection safety (3 cases)
   - Compare **at least 2 models** on **Triage F1, Draft Quality Score, Cost/email, and Latency (ms)**.
3. **Task 3 Evals (`>= 20` cases):**
   - Requirement extraction recall on long transcripts (6 cases)
   - Native-setting vs custom-code accuracy via Task 1 API (6 cases)
   - Hour-estimation reasonableness & schema validity (4 cases)
   - Follow-up scope diff accuracy (`MODIFIED` vs `OUT_OF_SCOPE_EXTRA_QUOTE`) (4 cases)
   - Compare **at least 2 models** on **Extraction/Diff Score, Cost/SOW, and Latency (ms)**.

### 9.2 Automated Software Testing Requirements
- **Unit & Integration Tests (`pytest` for Tasks 1 & 3; `vitest` for Task 2):**
  - Task 1: Sitemap parser, polite rate-limiter/resumable checkpointing, removed-article purge, escalation → learned memory → undo cycle, API contract validation.
  - Task 2: Strict TypeScript compile (`tsc --noEmit`), state-machine transition guards, Task 1 HTTP boundary mock, diff & learning extraction, 20-streak auto-send graduation & revocation on `FLAGGED_BAD`.
  - Task 3: Long-transcript chunker, Task 1 HTTP boundary mock, native-setting detection, follow-up scope diff classification, human approval gate enforcement.
- **Type Checking:** `mypy` (Tasks 1 & 3) and `tsc --noEmit` (Task 2) must pass with zero errors.

### 9.3 Evaluation Scoring Rubric & Pass Criteria
The assignment evaluates the system out of **100 points**; passing (`Fit`) requires **80–100 total** AND **≥ 60% in every single part** (plus passing the 30-minute live review and 10–30 hidden test cases):

| Part | Max | Min (60%) | Full-Score Standard |
| :--- | :--- | :--- | :--- |
| 1. Problem thinking & feature ideas | 15 | 9 | Client-valuable features, clear dropped-features list, unstated needs discovered |
| 2. UI/UX, architecture & agent design | 20 | 12 | Simple non-technical screens, single-job agents, diagram matches code |
| 3. Code quality in chosen language | 15 | 9 | Typed end-to-end, main-path tests, 1-command run, sensible 4-day commits |
| 4. Prompt design & self-improvement | 15 | 9 | Versioned prompts, JSON schemas, measurable & undoable human feedback |
| 5. Evals (quality, cost, speed, safety) | 20 | 12 | 20+ cases/task, ≥2 models compared, cost/task, retries, approval gates, bad-input safety |
| 6. Writing & demo | 15 | 9 | Concise honest write-up (6–10 pages total) + demo showing 1 failure & successes |

### 9.4 Required Written & Demo Deliverables
- **Total Writing Budget:** **6 to 10 pages total** across all markdown docs combined (`README.md` ≤ 1p, `DESIGN.md` 3–5p, `EVALS.md` 2–3p, `AI_LOG.md` ≤ 1p).
- **Writing Style:** Plain English, short sentences for a busy founder; *why before what*; numbers instead of adjectives (e.g., `"92% accurate at ₹0.40/answer"`); honest about what breaks.
- `README.md` (≤ 1 page): Summary and exact 1-command startup instructions.
- `DESIGN.md` (3–5 pages): Problem in own words, features chosen & dropped with reasons, architecture diagram matching code, model routing choices, what breaks, what to build next.
- `EVALS.md` (2–3 pages): ≥20 cases per task, ≥2 models compared per routing decision (20–30 evals), real numbers (accuracy %, ₹/USD cost, latency ms).
- `AI_LOG.md` (≤ 1 page): 5 most useful prompts + 1 time an AI answer was rejected and why (plus complete end-to-end chat thread export from both approved tools).
- **Demo Video (≤ 10 min):** First 30 seconds showing face, then all 3 tasks working together, plus at least 1 real failure case shown honestly.

---

## 10. Phased Development Plan

Implementation **must** follow these sequential phases. After each phase, verify all tests for that phase before proceeding.

1. **Phase 1 — Foundation, Environment & Task 1 Core Crawler + Storage:**
   - Initialize `task1_knowledge_brain/`, `task2_inbox_agent/`, `task3_meeting_to_sow/` skeletons, `.env.example`, and root `run.py` health monitor.
   - Implement Task 1 SQLite + float32 NumPy vector + FTS5 store, `brain_config`, polite resumable sitemap crawler, and daily sync diff logic (`ADDED`/`UPDATED`/`REMOVED`).
   - Verify with unit tests on mock sitemap/HTML + partial crawl resume test.
2. **Phase 2 — Task 1 Multimodal Vision, Hybrid RAG, API & Escalation UI:**
   - Implement Claude Vision screenshot captioning, hybrid RAG synthesis with citations + honest unknown detection, human expert escalation + undoable learned memory, OpenAPI docs, optional MCP endpoint, and Jinja2 UI screens.
   - Run full initial crawl of Brilliant Directories Solution Center and verify Task 1 tests + Task 1 eval script (≥20 cases).
3. **Phase 3 — Task 2 Inbox Agent (TypeScript End-to-End):**
   - Initialize Next.js strict TypeScript app + Drizzle SQLite schema.
   - Create `data/seed_emails.json` (≥50 realistic customer emails).
   - Implement Task 1 HTTP client, triage, tool-calling draft generator, human send/edit/rewrite diff learning + undo, 20-streak graduation & revocation, follow-up tracker, and UI screens.
   - Verify `tsc --noEmit`, `vitest`, and Task 2 eval script (≥20 cases).
4. **Phase 4 — Task 3 Meeting to Scope of Work (Python Multi-Agent):**
   - Record/prepare ≥3 role-played meeting transcripts in `data/transcripts/` (including 1 follow-up modifying the first).
   - Implement all 6 bounded agents, Task 1 HTTP client, human approval gate, undoable SOW learnings, and Jinja2 workbench UI.
   - Verify `mypy`, `pytest`, and Task 3 eval script (≥20 cases).
5. **Phase 5 — Single-Command Integration, Evals & Documentation:**
   - Wire `run.py` to start all 3 services in one command with cross-service health checks.
   - Run full end-to-end tests across all 3 tasks (including failure scenarios: Task 1 down, prompt injection, removed article, auto-send revocation).
   - Finalize `README.md`, `DESIGN.md`, `EVALS.md`, and `AI_LOG.md` within strict page limits.

---

## 11. AI Coding Agent Implementation Instructions

1. Read this entire `spec.md` before writing or modifying any code.
2. Build strictly phase by phase (Phases 1 → 5). Never attempt to generate all three tasks in one step.
3. Never mix Python and TypeScript/JS inside the same task folder.
4. Never copy Task 1 retrieval/crawler code into Task 2 or Task 3; always use Task 1's documented HTTP API.
5. Keep route handlers thin; place business logic in `services/` (Tasks 1 & 3) and `src/lib/` (Task 2).
6. Use versioned prompt files (`prompts/`) and strict JSON schemas (Pydantic/Zod) for every LLM call.
7. Ensure every learned memory/rule (`expert_knowledge`, `learning_memories`, `sow_learnings`) can be inspected, measured, and undone.
8. After completing each phase, report: files created/modified, features implemented, exact tests/evals run and their observed outputs, and any remaining gaps.
