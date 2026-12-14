# AI Tech Consultant | AI development log

## 1. AI tools used

I used Antigravity for the specification and initial implementation. The Antigravity backup ends with a recorded quota-exhaustion error. I continued in Codex. I reported receiving permission from Business Labs to switch tools. That permission has not been independently verified.

## 2. Five useful prompts

These are faithful summaries of my Codex requests.

1. **Start from the specification.** Read `spec.md` and the assignment before building the Inbox Agent. Preserving the completed Knowledge Brain mattered because both applications needed one source of product knowledge. The new strict TypeScript app used its HTTP API (commit `57ef9da`).
2. **Recover interrupted crawls.** Investigate why a sitemap sync blocked the browser and stayed RUNNING after restart. This exposed a recovery gap that a healthy API concealed. Background jobs gained progress reporting, cancellation and startup recovery (commit `09c4e0b`).
3. **Ground replies in evidence.** Use the email classification and verify each customer requirement before drafting. A relevant article could still leave part of a question unanswered. Drafts retained citations, unresolved requirements and review warnings (commit `5588444`).
4. **Learn from human corrections.** Preserve original drafts, require explicit memory approval and separate approval from delivery. This kept feedback reversible and protected the delivery count. Reviewers can deactivate memories, and simulated deliveries do not advance the autonomy streak.
5. **Check follow-up scope before quoting.** Recognize paraphrases, exclude administrative requests and justify incremental effort. This reduced the risk of billing twice. Separate change orders preserve approved scope and distinguish additions, removals and net effort.

## 3. Implementation I rejected

During manual testing, I challenged Task 3’s incorrect currency and pending-rate display because a client could misread a quotation. I requested explicit INR or USD selection throughout estimates and exports, with existing rates preserved. Regression tests checked legacy USD rates, missing INR rates, same-currency budget comparisons and refusal to convert mismatched currencies.

## 4. Human verification

I ran independent PowerShell checks, tested browser workflows and reviewed evaluation failures before approving subsequent phases or requesting corrections. The latest respective runs passed **281 automated tests** (53, 183 and 45). All three apps launched through `run.py` and returned HTTP 200 on their health endpoints. Live Claude evaluation and model comparison remain pending.

## 5. Conversation history

The Antigravity export accounts for 204 recorded steps through the quota error. Codex rollouts document later work. The commit history spans three days. The evidence audit identified a handoff gap, truncated tool output and compacted context. The submission manifest records which files passed the targeted privacy review and which should be withheld.
