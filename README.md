# AI Tech Consultant

Support and consulting teams spend time searching scattered documentation, answering repeat questions and reworking estimates when scope changes. This capstone connects three local applications so teams can reuse product evidence and review customer-facing work.

| Application | Workflow |
|---|---|
| [Knowledge Brain](http://localhost:8001) | Index help articles and custom documents, answer questions with citations, and escalate gaps to experts. |
| [Inbox Agent](http://localhost:3002) | Import emails, classify intent and urgency, draft replies, and review corrections before reusing them. |
| [Meeting to Scope of Work](http://localhost:8003) | Extract requirements from transcripts, estimate effort, compare changes with approved scope, and export approved proposals as HTML. |

Tasks 2 and 3 use Task 1’s HTTP API through `TASK1_BASE_URL`. They call `POST /api/v1/search` for relevant passages and `POST /api/v1/ask` for cited answers. Each application owns its SQLite database.

## Windows PowerShell quick start

Install Python 3.11 with the Windows `py` launcher and Node.js 24+ with npm. Run from the repository root.

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r task1_knowledge_brain\requirements.txt `
    -r task3_meeting_to_sow\requirements.txt
npm.cmd --prefix task2_inbox_agent ci
if (!(Test-Path .env)) { Copy-Item .env.example .env }
$env:OFFLINE_MOCK_MODE = "true"
$env:DAILY_SYNC_ENABLED = "false"
$env:INBOX_REAL_DELIVERY = "false"
$env:INBOX_AUTONOMY = "false"
```

**Start all three applications** with `.\.venv\Scripts\python.exe run.py`. Stop with Ctrl+C. On a fresh install, add a document in [Knowledge Brain Admin](http://localhost:8001/admin) before testing retrieval.

**Offline mode** simulates Claude without paid calls. Local HTTP retrieval still runs. The overrides above last only for this shell. For persistent offline use, set the same values in the root `.env` before opening a new shell. The template defaults to live mode.

**Live Claude** requires `OFFLINE_MOCK_MODE=false` and a private `ANTHROPIC_API_KEY`. Review `CLAUDE_FAST_MODEL` and `CLAUDE_BALANCED_MODEL` before starting. Live calls may incur charges. Never commit `.env`.

## Tests

Run from the root with the offline settings above.

```powershell
$python = (Resolve-Path .\.venv\Scripts\python.exe).Path
foreach ($task in 'task1_knowledge_brain', 'task3_meeting_to_sow') {
    Push-Location $task
    try { & $python -m pytest -q } finally { Pop-Location }
}
npm.cmd --prefix task2_inbox_agent test
```

**Verified status.** All three apps returned HTTP 200 on their health endpoints when started through `run.py`. The full crawl processed 1,560 articles without failures. The latest respective test runs passed 281 tests.

**Limitations.** Missing evidence goes to human review. Estimates are provisional. Real email delivery and autonomy are disabled. Genuine screenshot understanding and live Claude evaluations remain pending. Automatic requirement extraction, scope-change matching and knowledge grounding require further improvement.
### Recorded Meeting Validation

Three recorded role-play consultations, including a follow-up that changed the original scope, were completed and evaluated. Results and limitations are documented in EVALS.md. Recordings, transcripts and generated proposals are supplied separately as evaluation evidence. Live Claude validation and reliable automatic extraction of complex conversational requirements remain incomplete.
