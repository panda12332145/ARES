---
name: ares-review
description: ARES multi-dimensional security and quality review — code review, SAST (Semgrep + CodeQL), dependency audit, OWASP audit, authorized API pentest, test validation and an independent consolidation — producing audit/findings/<projeto>/REVIEW-NNN.json with permanent finding IDs tracked across remediation cycles. Use in the security_review stage or when the user asks to review/audit a project.
argument-hint: "[workspace/projetos/<projeto>]"
model: claude-opus-5-5
effort: high
---

# ARES Review

Target: `$ARGUMENTS` (default: the project in `ares.py --project <projeto> status`). Run the 8 checks; record what actually ran.

## Mandatory: `security-audit` (Cloudflare) methodology
Load the `security-audit` skill before any security check and apply it to every security analysis (guidance mode).
The validator rejects a review without an executed `security_audit` check, and every active confirmed `ARES-SEC`
finding must carry `trust_boundary`. Mapping to ARES:
| security-audit | ARES finding |
|---|---|
| `confirmed` (source trace + bounded observed result) | `confidence: confirmed`, severity by its anchors, `trust_boundary`, `verified_by` |
| `needs_validation` (exact unresolved fact, no severity) | `confidence: theoretical`, `status: unverified`, missing fact in `prerequisites`; severity `informational` |
| `rejected` (disproved candidate) | `status: false_positive` with the reason |
| defense-in-depth / checklist gap | `ARES-QA-NNN`, `informational` |
**Full audit mode** (only when the user asks for a full/comprehensive/end-to-end audit or pen-test): run its six
phases with output dir `audit/evidence/security-audit/<project>/run-<N>` (outside the target), then validate with
`node .claude/scripts/security-audit-validate.cjs findings <dir>/findings.json` and
`node .claude/scripts/security-audit-validate.cjs ledger <dir>/coverage-ledger.json` (Windows-safe wrapper: the
upstream CLIs refuse to run without O_NOFOLLOW; the wrapper reuses their validation logic unchanged), and import the
verified records into REVIEW-NNN.json. Its sandbox rule stands: never run target code without an OS-enforced sandbox;
keep such leads as `unverified`.

## The 8 checks
| # | Check (`checks[].name`) | Who | How |
|---|---|---|---|
| 1 | `code_review` | final-reviewer *or* vulnerability-researcher (diff mode) | `reviewing-code-changes`, `code-review-and-quality` over files changed this cycle |
| 2 | `sast` | scanner-runner → vulnerability-researcher | `run-sast.py --target <p>` (Semgrep + CodeQL in parallel) → triage every result |
| 3 | `dependencies` | scanner-runner → vulnerability-researcher | `run-deps.py --target <p>` (pip-audit + OSV) → reachable? fixed version? |
| 4 | `owasp_audit` | security-auditor | OWASP Top 10 / API Top 10 / ASVS / CWE manual audit |
| 5 | `api_pentest` | api-pentester | only if the app runs locally/staging and the host is in `manifests/targets.yaml`; else `not_run` + reason. Optional DAST: `run-dast.py --url ...` |
| 6 | `tests` | scanner-runner | `run-tests.py` + `run-api-tests.py`; regression tests for every finding marked fixed |
| 7 | `security_audit` | security-auditor + vulnerability-researcher, validated by a *different* agent | `security-audit` skill: name the trust boundary and observed result for each candidate, give every candidate to a fresh verifier that tries to disprove it, calibrate severity by its anchors; evidence = `audit/findings/<projeto>/AUDIT-<cycle>-security-audit.json` (or the full-audit run dir) |
| 8 | `independent_review` | you (orchestrator) | consolidate, dedupe, cross-check evidence, assign IDs/status |

Parallelism: steps 2+3 run together (one scanner-runner call each, in parallel); then 4, 5 and the triage part of 2/3
can run in parallel (read-only agents). Step 6 can run alongside 4/5. Step 7 validates the candidates from 1–5 (adversarial: the verifier never found the candidate). Step 8 waits for all.

## Consolidation rules (step 8)
- Merge `audit/findings/<projeto>/AUDIT-<cycle>-*.json`; dedupe by root cause + location.
- **Permanent IDs**: reuse the ID of the same issue from the previous REVIEW; new issues get the next `ARES-SEC-NNN`
  (`ARES-DEP-NNN` dependencies, `ARES-QA-NNN` quality, `ARES-ARC-NNN` architecture).
- Status vs. previous review: `fixed` (re-test evidence + regression test required), `persists`, `reappeared`,
  `false_positive` (reason), `accepted` (only if the user accepted it), `open` (new), `unverified`.
- Severity with rationale (impact × exploitability); confidence `confirmed` only with reproducible evidence.
- `summary` counts only active findings (not fixed / false_positive / accepted).

## Output
1. `audit/findings/<projeto>/REVIEW-NNN.json` following `.claude/scripts/schemas/review.schema.json`
   (`review_id`, `run_id`, `cycle`, `created_at`, `previous_review`, `status`, `summary`, `checks[8]`, `findings`).
2. Validate: `python .claude/scripts/validate-findings.py audit/findings/<projeto>/REVIEW-NNN.json --previous <previous>` — fix until VÁLIDO.
3. `audit/findings/<projeto>/REVIEW-NNN.md`: human summary (table by severity, what ran / did not run, top risks).
4. During an ARES run: `python .claude/scripts/ares.py --project <projeto> record-review audit/findings/<projeto>/REVIEW-NNN.json`.

Never report a check as `executed` without its evidence path. Missing tools → `not_run` with the reason.
