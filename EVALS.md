# AI Tech Consultant | Business Labs evaluation

## 1. Evaluation methodology

Offline mock mode replaces Claude with deterministic logic. Automated tests check individual rules and persistence. HTTP integration tests check how applications exchange evidence. Manual checks cover reviewer decisions and visible workflow changes.

The Knowledge Brain uses synthetic documents, the Inbox Agent uses 50 student-prepared emails, and Meeting to Scope of Work uses synthetic transcripts. All three datasets informed development. None is an independent test of generalization.

For this report, I reran the Task 1 evaluator in memory and checked both saved Task 2 reports against the email labels. Automated test counts, build checks, integration results, manual observations and the Task 3 console results come from prior verification. I did not repeat those runs.

## 2. Task 1 — Knowledge Brain

**44 automated tests passed independently.** The offline evaluator passed **20/20** cases. Mean answer latency was **6.47 ms**, P95 was **9.59 ms**, and API expenditure was **$0**. The run used an isolated in-memory SQLite database, so timing excludes normal disk and HTTP overhead.

- Ten text and five screenshot cases passed the answer keyword, expected source and citation checks. The evaluator reported 100% citation precision and evidence recall against fixture keywords.
- Three unanswerable questions and two removed-article questions returned UNKNOWN, cited nothing and opened expert escalations.
- Separate automated tests covered expert corrections, retrieval of learned knowledge and rollback.

The screenshot fixtures supplied text descriptions. They cannot establish whether a model can interpret pixels. The limited live article crawl also leaves full knowledge-base coverage unverified.

## 3. Task 2 — Inbox Agent

**181 automated tests passed independently.** Strict TypeScript checks, ESLint, the production build and offline HTTP integration passed in prior verification.

| Saved report metric | Baseline | Improved |
|---|---:|---:|
| Emails processed | 50/50 | 50/50 |
| Correct category | 31/50 (62%) | 50/50 (100%) |
| Human-review agreement | 37/50 (74%) | 42/50 (84%) |
| Grounded responses | 0/6 (0%) | 4/12 (33.33%) |
| Mean latency (ms) | 61.60 | 34.73 |
| Task 2 API expenditure | $0 | $0 |

**Correct classifications by expected category**

| Category | Baseline | Improved | Category | Baseline | Improved |
|---|---:|---:|---|---:|---:|
| How-to | 6/12 | 12/12 | Complaint | 0/7 | 7/7 |
| New project | 5/5 | 5/5 | Quote | 7/7 | 7/7 |
| Refund | 4/5 | 5/5 | Follow-up | 0/4 | 4/4 |
| Bug report | 4/5 | 5/5 | Other | 5/5 | 5/5 |

Review agreement compares the expected decision with draft readiness. Missing drafts and unanswered requirements count as review. The improved run produced **eight extra reviews and zero missed required reviews**.

Grounding depends on expected sources, lookup decisions or recorded coverage. Six more how-to emails entered the check after classification improved, so the rates cover different subsets. Each requirement needs matching cited evidence, with no unanswered items. Eight cases remained unresolved.

| Cases | Recorded obstacle |
|---|---|
| CSV member import and mandatory fields | Evidence failed to cover the requested steps or fields. |
| Membership plans, category import, mailbox creation and social links | No passage passed draft safety and evidence checks. |
| Recurring payments | Search returned no hits. Financial risk also required review. |
| Subscription cancellation | The citation failed to match the retrieved evidence. |

Prior manual checks covered editing and approving a reply, approving a proposed style memory, reusing it in a later matching draft and simulating delivery. Approval leaves the reply unsent. Simulation adds no genuine deliveries to the autonomy counter. Memory reuse demonstrates a workflow, without establishing causal quality gains or autonomous delivery reliability.

## 4. Task 3 — Meeting to Scope of Work

**38 automated tests passed independently**, and mypy passed. The latest independent 20-case synthetic run showed **47.85 ms mean latency** in the console and **$0 API expenditure**. No saved JSON report was available for this previously observed timing. Checks apply to different subsets.

| Check | Passed |
|---|---:|
| Target requirement found in long transcripts | 6/6 |
| Expected capability classification | 6/6 |
| Expected citation URL | 6/6 |
| Evidence present for classified capabilities | 10/10 |
| Task mapping and estimate consistency | 20/20 each |
| Follow-up change classification | 4/4 |
| Export blocked before approval and allowed afterward | 20/20 |

Synthetic knowledge responses make source checks repeatable. Evidence presence alone cannot establish factual accuracy. Estimate checks cover arithmetic, range ordering and supplied bounds. Actual project effort remains unmeasured.

Regression tests cover explicit INR and USD rates without conversion, same-currency budget comparisons and separate change orders. Approved scope stays immutable. Gross additions and removals determine net effort. Additional quotations cover priced additions or extensions, with unresolved work awaiting estimation and changes requiring approval.

## 5. Model comparison and cost analysis

Haiku is configured for query rewriting, triage and meeting discovery. Sonnet handles synthesis, vision, drafts, learning extraction and selected scope decisions. These choices remain provisional. The required 20–30 live evaluations per model decision are pending. Live quality, latency, token use and costs remain unevaluated. Offline spending was zero. Live calls could incur charges.

## 6. Reliability and failure testing

The three suites passed **263 independently verified automated tests** (44 + 181 + 38). Prior failure tests confirmed that unavailable Task 1 service, missing evidence and unsupported citations trigger review or clarification. Duplicate ingestion was blocked. Financial requests and prompt injection could not bypass review. Unapproved exports stayed locked, and follow-up changes preserved approved versions.

## 7. Limitations and next evaluation steps

Complete ingestion and test genuine screenshot understanding. Record and transcribe the **three pending role-play meetings**. Retest the eight grounding gaps, then evaluate unseen examples with a fixed knowledge-dependent subset. Compare live Claude models on matched inputs. Validate authentication, delivery receipts and failure recovery before production use.
