# Meeting to Scope of Work

Python 3.11, FastAPI, SQLite and server-rendered Jinja. From the repository root in PowerShell, use the existing shared environment. Only install the requirements if missing.

```powershell
.\.venv\Scripts\python.exe -m pip install -r task3_meeting_to_sow\requirements.txt
$env:OFFLINE_MOCK_MODE="true"
$env:INBOX_REAL_DELIVERY="false"
$env:INBOX_AUTONOMY="false"
.\.venv\Scripts\python.exe run.py
```

Use http://localhost:8003 and /docs. The launcher also starts Task 1 on 8001 and Task 2 on 3002. Use --only task3 for the workbench alone. Keep the Knowledge Brain running in the same mode. Both Python services read the root .env. Set OFFLINE_MOCK_MODE=true there for routine development. The local reviewer ID is an audit label. Keep this single-user tool on a trusted workstation.

## Workflow

1. Create a project and select USD or INR and optionally set an hourly rate. New API requests use currency and hourly_rate. The legacy hourly_rate_usd and SOW_HOURLY_RATE default apply to USD only. Supply INR rates explicitly. Proposals compare only one clearly denominated matching budget. No conversion is performed. Add one or more initial meetings using pasted text or UTF-8 TXT/Markdown. Use one speaker per line, optionally prefixed by [hh:mm:ss]. Keep private originals in ignored data/transcripts. Record participants, recording reference and duration.
2. Process pending meetings. The page polls with HTML refresh. Review transcript line references, warnings, tasks, citations and open questions. The discovery agent distinguishes functional and non-functional requests, objectives, constraints, assumptions, questions, dependencies, exclusions and acceptance criteria. Offline extraction uses sentence and keyword rules and may include background dialogue.
3. Enter a reviewer ID and confirm the decision. Reject with a reason or enter an amendment and optional replacement executive summary to create a new pending version. Active notes carry forward. Undo removes the selected note from a new revision. Historical versions keep their content. Notes never silently override arithmetic or verified capabilities. Export is an HTML attachment only after approval.
4. Add a follow-up after approval. Use explicit change/removal verbs and a requirement ID for precise matching. The comparison uses the latest approved baseline. Omitted items carry forward. Resolve a pending change order before starting an unrelated one. Positive changes and extra quotes are itemized separately, without assuming removed work provides a credit. The revised total includes priced changes. Gross additions count every positive hour delta, including absorbed work. Removed effort is a positive magnitude. Net change equals gross minus removed hours and must reconcile to the new task total. The extra quotation includes only priced extensions and out-of-scope additions. Negative changes do not authorize credits. A modification without a defensible increment retains the prior allowance and flags further estimation. A newly requested delivery channel or platform adds one validation hour per extra path. For unverified work this covers discovery only. Baseline tasks reclassified as non-billable are identified as corrections in the new order. Saved approved snapshots never change.

## Service and storage

The first startup runs app/001.sql against SOW_DB (default data/sow.db). Migration app/002.sql adds currency and hourly_rate on first startup after the upgrade. Historical projects retain their USD values and approved documents are unchanged. The version JSON snapshot contains requirements, evidence, task estimates, change records and the rendered proposal. Separate tables retain transcripts, segments, reviewer decisions, guidance and per-agent telemetry. SQLite write transactions claim pending work, then commit completed deliverables atomically. Failed work can be retried. A crashed processing claim expires after one hour and can be reclaimed using the process endpoint.

All routes below start with /api/v1. See /docs for JSON schemas. POST uses JSON unless marked multipart. Responses use success, message, data and error except downloaded HTML.

| Route | Purpose |
|---|---|
| GET health, metrics | Task 1 reachability and per-run telemetry |
| GET or POST projects | List or create. Including meetings runs discovery immediately |
| GET projects/{p} | Meetings, agent status, reviews, learnings and versions |
| POST projects/{p}/meetings, /upload | Save JSON meeting or multipart file with meeting_title, meeting_date and is_followup |
| POST projects/{p}/process, /followup | Process pending meetings or ingest and compare one follow-up |
| GET projects/{p}/versions | History |
| GET projects/{p}/versions/{v} | Snapshot. Append /requirements, /estimates, /proposal or /comparison for individual sections |
| POST projects/{p}/versions/{v}/approve, /reject, /request-changes | reviewer, confirm=true, comments and optional executive_summary on revisions |
| GET projects/{p}/versions/{v}/export | Approved HTML or 403 APPROVAL_REQUIRED |
| POST learnings/{key}/undo | Deactivate note and create a draft |

Task 1 access uses only HTTP search and ask via the named read-only Claude tools. Search must confirm a compatible mode before ask. The fit check requires HIGH confidence and matching article ID, chunk, URL and snippet. The tool budget defaults to 12 pairs per run. A missing URL or inadequate evidence leaves discovery work only. Configure limits and the rate card in .env.example. Base effort depends on the verified path. Integration and migration each add a base unit for interface or data checks. Reliability constraints and explicit dependencies each add half a unit rounded up. Added units are capped at one for discovery or two for implementation. QA is rounded up and included in all three estimates. Discovery hours cover investigation and validation only. The rules are planning heuristics, not historical measurements. The planning range uses 75%, 100% and 150% of base effort plus QA. Estimated savings use a conservative custom base comparison.

## Verification and student evaluation

From this directory with OFFLINE_MOCK_MODE=true:

```powershell
..\.venv\Scripts\python.exe -m pytest -q
..\.venv\Scripts\python.exe -m mypy app tests evals
..\.venv\Scripts\python.exe -m evals.run --synthetic
git diff --check
```

45 automated tests passed. The offline synthetic evaluation passed 92/92 applicable checks across 20 cases at 49.15 ms mean latency and $0 API cost. Three genuine recorded meetings and live Claude comparisons remain pending.

In the connected UI check, CSV import stayed unchanged and verified, analytics was removed, and the timeline changed to six weeks. Mobile apps were excluded with a separate quote pending. SMS added five discovery hours and zero implementation hours. The revised estimate was 13 hours at INR 13,000, with zero net hours added. Approved Version 1 was preserved. Version 2 remained review-pending with export locked.

The HTTP test launches a real isolated Task 1 server on a free loopback port. Synthetic probes use controlled HTTP fixtures. Neither requires a paid key. The evaluator approves only disposable evaluation versions to test the export gate.

Copy evals/meetings.json to a private file in data/transcripts. Populate its array with your three actual recordings in order. Each entry needs project (stable label), meeting (meeting_title, meeting_date YYYY-MM-DD, raw_text, is_followup, optional participants, recording_reference and duration_minutes). Use the same project label for meetings one and two and set is_followup=true on the second. Use another label for the third. Optional expected fields per entry:

- expected is an array of required verbatim substrings.
- fits and sources map requirement substrings to fit enums and article URLs respectively.
- changes lists all expected change labels including UNCHANGED, with repetitions.
- hours is [minimum,maximum] for total likely effort.

Run ..\.venv\Scripts\python.exe -m evals.run --file data/transcripts/cases.json against a disposable offline Knowledge Brain. Use an isolated Task 1 instance since its API can write telemetry. A zero denominator means no evaluation for that metric. Grounding checks evidence presence, sources checks expected URLs, and reference recall uses substring matching. Synthetic metrics do not measure real-world quality.

Only after separate authorization for paid tests, configure both services for live use and ANTHROPIC_API_KEY. Add --live --compare to run both configured Claude model assignments with fast and balanced roles exchanged. SOW_PRICES maps exact model IDs to input/output USD per million tokens. Unknown live costs remain null. Cost excludes Task 1. Inspect fallback stages before interpreting any comparison.
