---
name: ares-review
description: ARES multi-dimensional security and quality review — code review, SAST (Semgrep + CodeQL), dependency audit, OWASP audit, authorized API pentest, test validation and an independent consolidation — producing audit/findings/REVIEW-NNN.json with permanent finding IDs tracked across remediation cycles. Use in the security_review stage or when the user asks to review/audit a project.
argument-hint: "[workspace/projetos/<projeto>]"
model: claude-opus-5-5
effort: high
---

# ARES Review

Target: `$ARGUMENTS` (default: the project in `ares.py status`). Run the 7 checks; record what actually ran.

## The 7 checks
| # | Check (`checks[].name`) | Who | How |
|---|---|---|---|
| 1 | `code_review` | final-reviewer *or* vulnerability-researcher (diff mode) | `reviewing-code-changes`, `code-review-and-quality` over files changed this cycle |
| 2 | `sast` | scanner-runner → vulnerability-researcher | `run-sast.py --target <p>` (Semgrep + CodeQL in parallel) → triage every result |
| 3 | `dependencies` | scanner-runner → vulnerability-researcher | `run-deps.py --target <p>` (pip-audit + OSV) → reachable? fixed version? |
| 4 | `owasp_audit` | security-auditor | OWASP Top 10 / API Top 10 / ASVS / CWE manual audit |
| 5 | `api_pentest` | api-pentester | only if the app runs locally/staging and the host is in `manifests/targets.yaml`; else `not_run` + reason. Optional DAST: `run-dast.py --url ...` |
| 6 | `tests` | scanner-runner | `run-tests.py` + `run-api-tests.py`; regression tests for every finding marked fixed |
| 7 | `independent_review` | you (orchestrator) | consolidate, dedupe, cross-check evidence, assign IDs/status |

Parallelism: steps 2+3 run together (one scanner-runner call each, in parallel); then 4, 5 and the triage part of 2/3
can run in parallel (read-only agents). Step 6 can run alongside 4/5. Step 7 waits for all.

## Consolidation rules (step 7)
- Merge `audit/findings/AUDIT-<cycle>-*.json`; dedupe by root cause + location.
- **Permanent IDs**: reuse the ID of the same issue from the previous REVIEW; new issues get the next `ARES-SEC-NNN`
  (`ARES-DEP-NNN` dependencies, `ARES-QA-NNN` quality, `ARES-ARC-NNN` architecture).
- Status vs. previous review: `fixed` (re-test evidence + regression test required), `persists`, `reappeared`,
  `false_positive` (reason), `accepted` (only if the user accepted it), `open` (new), `unverified`.
- Severity with rationale (impact × exploitability); confidence `confirmed` only with reproducible evidence.
- `summary` counts only active findings (not fixed / false_positive / accepted).

## Output
1. `audit/findings/REVIEW-NNN.json` following `.claude/scripts/schemas/review.schema.json`
   (`review_id`, `run_id`, `cycle`, `created_at`, `previous_review`, `status`, `summary`, `checks[7]`, `findings`).
2. Validate: `python .claude/scripts/validate-findings.py audit/findings/REVIEW-NNN.json --previous <previous>` — fix until VÁLIDO.
3. `audit/findings/REVIEW-NNN.md`: human summary (table by severity, what ran / did not run, top risks).
4. During an ARES run: `python .claude/scripts/ares.py record-review audit/findings/REVIEW-NNN.json`.

Never report a check as `executed` without its evidence path. Missing tools → `not_run` with the reason.
