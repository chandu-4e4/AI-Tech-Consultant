# AI Tech Consultant | Business Labs evaluation

## 1. Evaluation methodology

Offline mock mode replaces Claude with deterministic logic. Automated tests check individual rules and persistence. HTTP integration tests check how applications exchange evidence. Manual checks cover reviewer decisions and visible workflow changes.

The Knowledge Brain uses synthetic documents, the Inbox Agent uses 50 student-prepared emails, and Meeting to Scope of Work uses synthetic transcripts. All three datasets informed development. None is an independent test of generalization.

This report uses the latest respective test runs, prior integration checks and the saved final evaluation reports. The Task 1 fixture timings come from an earlier in-memory run.

## 2. Task 1 — Knowledge Brain

**53 automated tests and mypy passed.** The offline fixture evaluator passed **20/20**. An earlier isolated in-memory run measured 6.47 ms mean and 9.59 ms P95 at $0 API cost. Those timings exclude normal disk and HTTP overhead.

- Ten text and five screenshot cases passed the answer keyword, expected source and citation checks. The evaluator reported 100% citation precision and evidence recall against fixture keywords.
- Three unanswerable questions and two removed-article questions returned UNKNOWN, cited nothing and opened expert escalations.
- Separate automated tests covered expert corrections, retrieval of learned knowledge and rollback.

The full website crawl processed 1,560 articles with zero failures. Incremental sync processed 1,560 with zero failures, additions or updates and removed 10 obsolete navigation entries. The index has 1,560 active articles. Robots restrictions were respected. Genuine screenshot understanding remains unverified because the screenshot fixtures supplied text descriptions.

## 3. Task 2 — Inbox Agent

**183 automated tests, TypeScript checks and lint passed.** The production build and offline HTTP integration passed in prior verification. The final run used the expanded Task 1 index in offline mock mode. See [the saved final report](task2_inbox_agent/evals/final_results.json).

| Saved report metric | Baseline | Earlier improved | Final connected |
|---|---:|---:|---:|
| Emails processed | 50/50 | 50/50 | 50/50 |
| Correct category | 31/50 (62%) | 50/50 (100%) | 50/50 (100%) |
| Human-review accuracy | 37/50 (74%) | 42/50 (84%) | 42/50 (84%) |
| Grounded responses | 0/6 (0%) | 4/12 (33.33%) | 4/12 (33.33%) |
| Mean latency (ms) | 61.60 | 34.73 | 244.33 |
| Task 2 API expenditure | $0 | $0 | $0 |

**Correct classifications by expected category**

| Category | Baseline | Improved | Category | Baseline | Improved |
|---|---:|---:|---|---:|---:|
| How-to | 6/12 | 12/12 | Complaint | 0/7 | 7/7 |
| New project | 5/5 | 5/5 | Quote | 7/7 | 7/7 |
| Refund | 4/5 | 5/5 | Follow-up | 0/4 | 4/4 |
| Bug report | 4/5 | 5/5 | Other | 5/5 | 5/5 |

Review agreement compares the expected decision with draft readiness. Missing drafts and unanswered requirements count as review. The final connected run produced **eight extra reviews and zero missed required reviews**.

Grounding depends on expected sources, lookup decisions or recorded coverage. Six more how-to emails entered the check after classification improved, so the rates cover different subsets. Each requirement needs matching cited evidence, with no unanswered items. Eight cases remained unresolved.

| Cases | Recorded obstacle |
|---|---|
| CSV member import and mandatory fields | Evidence failed to cover the requested steps or fields. |
| Membership plans and subscription cancellation | Retrieved passages did not provide a safe, verified procedure. |
| Recurring payments | Financial risk required review. |
| Category import, mailbox creation and social links | Task 1 abstained on the submitted queries. |

Prior manual checks covered editing and approving a reply, approving a proposed style memory, reusing it in a later matching draft and simulating delivery. Approval leaves the reply unsent. Simulation adds no genuine deliveries to the autonomy counter. Real delivery and autonomy remain disabled. Memory reuse demonstrates a workflow, without establishing causal quality gains or autonomous delivery reliability.

## 4. Task 3 — Meeting to Scope of Work

**45 automated tests and mypy passed.** The final saved evaluation passed **92/92 applicable checks across 20 synthetic cases**, with **49.15 ms mean latency** and **$0 API expenditure**. It used mocked Task 1 responses. See [the saved synthetic report](task3_meeting_to_sow/evals/synthetic_results.json).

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

In the connected UI check, CSV import stayed unchanged and verified, analytics was removed, and the timeline changed to six weeks. Mobile apps were excluded with a separate quote pending. SMS added five discovery hours and zero implementation hours. The revised estimate was 13 hours at INR 13,000, with zero net hours added. Approved Version 1 was preserved. Version 2 remained review-pending with export locked.

## 5. Model comparison and cost analysis

Haiku is configured for query rewriting, triage and meeting discovery. Sonnet handles synthesis, vision, drafts, learning extraction and selected scope decisions. These choices remain provisional. The required 20–30 live evaluations per model decision are pending. Live quality, latency, token use and costs remain unevaluated. Offline spending was zero. Live calls could incur charges.

## 6. Reliability and failure testing

The latest respective suites passed **281 automated tests** (53 + 183 + 45). All three apps started through `run.py` and returned HTTP 200 from their health endpoints. Prior failure tests confirmed that unavailable Task 1 service, missing evidence and unsupported citations trigger review or clarification. Duplicate ingestion was blocked. Financial requests and prompt injection could not bypass review. Unapproved exports stayed locked, and follow-up changes preserved approved versions.

## 7. Limitations and next evaluation steps


Test genuine screenshot understanding on permitted images. Improve automatic requirement extraction, scope-change matching and effort estimation using the three completed recorded role-play meetings. Retest the eight grounding gaps, then evaluate unseen examples with a fixed knowledge-dependent subset. Compare live Claude models on matched inputs. Validate authentication, delivery receipts and failure recovery before production use.


## 8. Recorded Client Meeting Evaluation

Three client consultations were role-played with a friend, recorded with consent, and transcribed locally using Faster Whisper (base.en, CPU, INT8).

| Meeting | Original estimated hours | Reviewed estimated hours | Original cost | Reviewed cost |
|---|---:|---:|---:|---:|
| Initial business directory consultation | 130 | 40 | INR 130,000 | INR 40,000 |
| Follow-up scope changes | 94 | 45 | INR 94,000 | INR 45,000 |
| Healthcare professionals directory | 140 | 48 | INR 140,000 | INR 48,000 |

### Observed Results

- Meeting 1: Automatic extraction incorrectly included conversational statements as development tasks. Human-reviewed requirements reduced unnecessary estimates. The reviewed version was approved for discovery planning only.
- Meeting 2: SMS requirements and separate mobile application quotation were identified. The approved baseline was preserved. However, analytics removal and timeline replacement remained incorrect after human review.
- Meeting 3: Raw transcription produced fragmented requirements and inflated estimates. Human-reviewed input correctly captured the major requirements and medical information exclusion. Budget currency remained unresolved.

### Limitations

All recorded meeting evaluations ran in offline mock mode. The reviewed estimates represent discovery effort only, not verified implementation costs. Human-reviewed input improved output quality but does not demonstrate automatic learning or correction of the underlying extraction algorithm.

Incorrect proposals were rejected or retained for review. Export remained locked for unapproved versions.

Recordings, raw transcripts, reviewed requirements and generated SOW results are retained as separate submission evidence.
