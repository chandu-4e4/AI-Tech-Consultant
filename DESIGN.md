# AI Tech Consultant — Engineering design

## 1. Problem understanding

Support staff search scattered help articles, answer similar emails repeatedly and estimate software changes from incomplete meeting notes. A mistake in one place can become a promise elsewhere. For example, overlooking a built-in import tool can lead to both a misleading support reply and an unnecessary development quote.

The three applications share one source of product evidence. An expert correction can improve future replies and proposals without changing either application. Another software business can supply its own sitemap and documents, configure its support voice and set its rate card. Its team still needs to validate the terminology, risk rules and effort assumptions.

## 2. System architecture

`run.py` starts three local web processes and checks their health. Each owns a SQLite database and a model gateway. The gateways share Claude configuration. There is no separate gateway server.

```mermaid
flowchart TB
    H["Human reviewers"]
    I["Inbox Agent · 3002"]
    S["Meeting to SOW · 8003"]
    K["Knowledge Brain · 8001"]
    H <-->|Drafts and corrections| I
    H <-->|Proposals and decisions| S
    H <-->|Escalations and answers| K
    I -->|HTTP search and ask| K
    S -->|HTTP search and ask| K
    I <--> ID[("inbox.db · feedback and memory")]
    S <--> SD[("sow.db · versions and decisions")]
    K <--> KD[("knowledge_brain.db · active evidence")]
    I -.->|Local model gateway| C["Claude API · live only"]
    S -.->|Local model gateway| C
    K -.->|Local model gateway| C
```

Tasks 2 and 3 call `POST /api/v1/search` for ranked passages and `POST /api/v1/ask` for an answer with citations. This keeps indexing, source removal and expert corrections under Task 1’s control. Direct database access would couple both clients to its schema and could bypass those checks. HTTP adds latency and an availability dependency, so clients must be able to leave questions unresolved.

## 3. Task 1 — Knowledge Brain

**Collection.** The crawler follows sitemap indexes and uses breadcrumbs to preserve category, folder and article. Missing hierarchy falls back to Uncategorized and General. Robots checks, per-host delays, limited concurrency and backoff reduce pressure on the source site. Full crawls record page status in batches so failed pages can be retried without restarting from zero.

Incremental sync compares article and image hashes even when sitemap dates have not changed. This costs extra requests but catches silent edits. Removed sources leave active retrieval. A background job exposes progress and cancellation. Startup marks interrupted sync jobs as paused so a stale running flag does not block recovery.

**Retrieval.** Overlapping chunks retain context near boundaries. SQLite FTS5 ranks literal terms such as field names. Cosine similarity ranks local embeddings. Reciprocal rank fusion combines their positions because the raw scores have different scales. Offline mode substitutes deterministic hash vectors for FastEmbed, so its ranking can differ from live operation.

Reranking favors the requested action and its object. The answer service checks cited evidence against the request, rejects citation IDs outside the retrieved set and can lower confidence when sources compete. Offline answers quote complete source blocks and flag potentially missing steps. An unresolved question can enter the expert queue. Resolving it indexes a versioned expert answer. Undo removes that correction from active retrieval while preserving its history.

**Screenshots.** Image hashes and prompt versions allow caption reuse. The live vision prompt requests visible text, controls, settings and menu paths. Caption chunks link back to the article and image. Offline captions use alt text or article context and cannot establish what appears in the pixels.

## 4. Task 2 — Inbox Agent

Next.js uses strict TypeScript, Zod validation and Drizzle. Manual entry and JSON or CSV imports share validation. A SHA-256 fingerprint covers sender address, normalized subject and body, and receipt time. Reimporting a row is safe, although changing its timestamp creates a distinct message.

Triage identifies How-to, New project, Refund, Complaint, Quote, Follow-up, Bug report or Other. It also records urgency, sentiment, intent and risk. A status inquiry about an existing refund illustrates why category and risk are separate. It can be a follow-up while still requiring financial review.

For product questions, the agent makes at most two knowledge tool rounds. It checks coverage per request and rechecks the cited chunk, article, URL and text before drafting. The composer limits replies to verified passages and permitted wording. Missing support leaves an unanswered item or a clarification draft. This sacrifices some coverage to avoid confident but irrelevant instructions.

Reviewers can accept, edit, rewrite or reject. The original draft and final decision remain separate. Corrections can produce pending guidance. Only approved, active preferences matching the category and context influence later drafts. Recorded memory IDs make that influence traceable. Deactivation or undo affects future work. A reviewer’s product claim still needs evidence.

**Delivery.** Eligibility requires 20 consecutive qualifying live deliveries in the same category. Each needs human acceptance, zero subject and body differences after normalizing line endings, trailing whitespace and the standard signature, and a unique delivery receipt. Simulations, unsent approvals and automatic sends earn no credit.

Real delivery and autonomy remain disabled. Activation requires live configuration, an operator key and explicit category authorization. High confidence alone cannot override financial, legal, security, urgency, injection or evidence checks. Corrections, poor audits, reopened issues, failed or uncertain deliveries and manual revocation reset progress. Emergency stop disables all categories. A durable claim prevents duplicate sends. Only explicit non-acceptance marked retryable permits another attempt. An ambiguous outcome requires provider reconciliation.

## 5. Task 3 — Meeting to Scope of Work

Six agents exchange validated records. Each handoff preserves enough detail for a reviewer to trace the estimate back to the meeting.

1. **TranscriptChunkerAgent** splits saved transcripts into overlapping segments with speaker names, offsets and line references.
2. **ConsultantDiscoveryAgent** turns segments into quoted requirements, objectives, constraints, assumptions, exclusions and questions. It separates consultant dialogue and administrative work from billable tasks.
3. **KBFitCheckerAgent** checks requirements through Task 1. A high-confidence answer must match search evidence. The result distinguishes native configuration, configuration plus minor work, custom code and unresolved capability. Missing evidence does not establish a need for custom code.
4. **DeveloperEstimatorAgent** applies configured base hours, dependency and complexity adjustments, and QA effort. It returns minimum, likely and maximum hours. Unknown capabilities receive discovery estimates only.
5. **ScopeDiffAgent** runs on follow-ups before proposal writing. It compares requests with the latest approved scope, carries omitted items forward and flags uncertain changes. Gross additions minus removed hours must equal the net change. Explicit schedule changes replace the active constraint without adding hours. Work excluded for separate quotation stays outside the main estimate. The extra quotation excludes absorbed work and unpriced extensions. Removals do not automatically authorize credits.
6. **ProposalWriterAgent** assembles the scope, tasks, estimates, risks and next steps. Python calculates costs using the project’s USD or INR rate. Legacy USD rates retain their meaning. Budget comparisons require matching currencies.

Each change order starts in review. Amendments and undo create new versions. Approved snapshots remain intact. HTML export returns HTTP 403 until a reviewer explicitly approves that version.

## 6. Model selection and cost strategy

The fast tier, Claude Haiku, handles query rewriting, email classification and meeting discovery. The balanced tier, Claude Sonnet, handles answer synthesis, vision, reply composition, learning extraction and selected scope decisions. These are provisional choices based on task complexity. Arithmetic, validation and authorization stay in code.

Versioned prompts and telemetry support comparisons by model, latency, usage and estimated cost. Offline mode uses deterministic substitutes while retaining local HTTP and database operations. Live mode sends data to Claude and may incur charges. No live cost or quality advantage has been established.

## 7. Reliability, security and safety

Pydantic and Zod validate inputs and model outputs. Timeouts and bounded retries limit stalls. Transactions and processing claims protect against duplicate work. Untrusted messages and transcripts are separated from model instructions. Injection checks and restricted tools reduce risk but cannot guarantee detection.

Review decisions, model traces and delivery events provide an audit trail. Reviewer names are local identifiers. The operator key protects sensitive delivery actions, but the applications lack system-wide authentication and role enforcement. Task 1 binds to all network interfaces under the launcher. Use a trusted, restricted network.

## 8. Features chosen, deferred and trade-offs

SQLite and local deployment keep setup small and make isolated tests practical. In-process workers avoid a separate queue service. Write contention, process interruptions and local vector scans limit scale.

The implementation differs from the specification in several places. Task 2 has a follow-up mailbox and schema but lacks dedicated follow-up management endpoints. Graduation establishes eligibility. A trusted caller must still invoke automated dispatch. Task 3 runs from `task3_meeting_to_sow` and uses Python’s `sqlite3` and direct Claude HTTP calls instead of the specified async database and Claude SDK libraries.

## 9. Verified results and current limitations

The latest respective runs passed **281 automated tests** across Task 1 (53), Task 2 (183) and Task 3 (45). All three applications started through `run.py` and returned HTTP 200 from their health endpoints.

Task 1’s full crawl processed 1,560 articles with zero failures. Incremental sync processed 1,560 with zero failures, additions or updates, and removed 10 obsolete navigation entries. There are 1,560 active articles. Robots restrictions were respected. Genuine screenshot understanding remains unverified.

The Task 2 baseline and final connected runs cover the same 50 emails in offline mock mode. The final run averaged 244.33 ms and incurred $0 in API costs. See [the final report](task2_inbox_agent/evals/final_results.json).

| Measure | Baseline | Final connected |
|---|---:|---:|
| Classification accuracy | 62% | 100% |
| Human-review agreement | 74% | 84% |
| Grounded responses | 0/6 | 4/12 (33.33%) |

Better classification brought six more questions into retrieval. Eight cases received extra review and zero required reviews were missed. The evaluator counts unresolved requirements as needing review, even when a draft exists.

Task 3 passed 92/92 applicable checks across 20 synthetic cases using mocked Task 1 responses. The mean was 49.15 ms and API cost was $0. The three genuine recorded meetings and transcript evaluation remain pending, as do live Claude evaluation and model comparison. See [the synthetic report](task3_meeting_to_sow/evals/synthetic_results.json).

## 10. Future improvements

Test screenshot-only questions against real images where permitted. Evaluate citation correctness and abstention on unseen emails and three recorded meetings, including a scope change. Compare live models on the same cases for quality, latency and cost. Before wider deployment, add authenticated roles, secure hosting, dedicated follow-up management and durable delivery scheduling with receipt reconciliation.
