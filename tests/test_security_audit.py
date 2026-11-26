"""security-audit (Cloudflare) is mandatory for every security analysis."""
from __future__ import annotations

import json
import shutil
import subprocess
import sys

import pytest
import yaml

from conftest import REPO, SCRIPTS
from test_config import AGENTS, frontmatter

SKILL = REPO / ".claude" / "skills" / "security-audit"
SECURITY_AGENTS = {"security-auditor", "vulnerability-researcher", "api-pentester", "final-reviewer"}


def test_skill_vendored_and_pinned():
    assert (SKILL / "SKILL.md").exists() and (SKILL / "LICENSE.upstream").exists()
    lock = yaml.safe_load((REPO / "manifests" / "skills-lock.yaml").read_text(encoding="utf-8"))
    entry = next(s for s in lock["skills"] if s["name"] == "security-audit")
    assert entry["repository"].endswith("cloudflare/security-audit-skill") and entry["license"] == "MIT"


def test_every_security_agent_preloads_it():
    for a in AGENTS:
        if a.stem in SECURITY_AGENTS:
            assert frontmatter(a)["skills"][0] == "security-audit", a.stem


def test_every_security_route_includes_it():
    routes = yaml.safe_load((REPO / "manifests" / "routing.yaml").read_text(encoding="utf-8"))["routes"]
    for r in routes:
        if r["agent"] in SECURITY_AGENTS:
            assert "security-audit" in r["skills"], r["task"]


def review(checks, findings=()):
    findings = list(findings)
    active = [f for f in findings if f["status"] not in ("fixed", "false_positive", "accepted")]
    summary = {s: sum(f["severity"] == s for f in active) for s in ("critical", "high", "medium", "low", "informational")}
    return {"review_id": "REVIEW-001", "run_id": "r", "cycle": 0, "created_at": "2026-11-26", "status": "findings_detected",
            "summary": summary, "checks": checks, "findings": findings}


FINDING = {"id": "ARES-SEC-001", "title": "SQL injection em /users", "severity": "high", "confidence": "confirmed",
           "category": "injection", "affected_file": "app/db.py", "impact": "leitura de dados de outros usuários",
           "evidence": "audit/evidence/sast/x/results.sarif linha 10 + teste test_sqli", "recommendation": "query parametrizada",
           "status": "open"}
SA_OK = {"name": "security_audit", "status": "executed", "evidence": "audit/findings/AUDIT-0-security-audit.json"}


def validate(tmp_path, data):
    p = tmp_path / "REVIEW-001.json"
    p.write_text(json.dumps(data), encoding="utf-8")
    return subprocess.run([sys.executable, str(SCRIPTS / "validate-findings.py"), str(p)],
                          capture_output=True, text=True, encoding="utf-8")


def test_review_without_security_audit_check_is_invalid(tmp_path):
    r = validate(tmp_path, review([{"name": "sast", "status": "executed", "evidence": "x"}]))
    assert r.returncode == 1 and "security_audit" in r.stdout


def test_security_audit_not_run_is_invalid(tmp_path):
    r = validate(tmp_path, review([{"name": "security_audit", "status": "not_run", "notes": "pulei"}]))
    assert r.returncode == 1


def test_confirmed_sec_finding_requires_trust_boundary(tmp_path):
    r = validate(tmp_path, review([SA_OK], [FINDING]))
    assert r.returncode == 1 and "trust_boundary" in r.stdout
    ok = {**FINDING, "trust_boundary": "usuário anônimo -> parâmetro q -> SQL sem bind -> lê tabela users de outros"}
    r = validate(tmp_path, review([SA_OK], [ok]))
    assert r.returncode == 0, r.stdout


def test_security_prompt_injects_reminder(ares):
    out = ares.hook("user-prompt-submit.py", {"prompt": "faça uma auditoria de segurança da API"})
    assert "security-audit" in out["hookSpecificOutput"]["additionalContext"]
    assert ares.hook("user-prompt-submit.py", {"prompt": "crie um endpoint de clientes"}) == {}


NODE = shutil.which("node")
WRAPPER = SCRIPTS / "security-audit-validate.cjs"


@pytest.mark.skipif(not NODE, reason="Node.js ausente")
@pytest.mark.parametrize("test_file", ["validate-findings.test.cjs", "validate-coverage-ledger.test.cjs"])
def test_upstream_validator_suites(test_file):
    """Upstream suites. On Windows the upstream CLI refuses to run (no O_NOFOLLOW), so only CLI-spawning
    tests may fail there; the in-process validation tests must all pass."""
    r = subprocess.run([NODE, "--test", test_file], cwd=SKILL, capture_output=True, text=True, encoding="utf-8")
    if sys.platform != "win32":
        assert r.returncode == 0, r.stdout[-2000:]
        return
    failed = [l for l in r.stdout.splitlines() if l.startswith("✖") and "failing tests" not in l]
    assert all("CLI" in l for l in failed), failed


def _src(kind="entrypoint", file="src/handler.c", line=10):
    return {"kind": kind, "file": file, "line": line, "scope": "handle", "description": "Attacker data reaches the operation."}


CF_CONFIRMED = {
    "verdict": "confirmed", "fingerprint": "src-handler-missing-check", "title": "Missing ownership check",
    "description": "An attacker can reach an operation without the intended ownership check.",
    "root_cause": "handle omits the ownership check before changing the object.",
    "intended_behavior": "Only the object's owner can change it.",
    "trace": [_src(), _src("propagation", "src/model.c", 20), _src("sink", "src/store.c", 30)],
    "evidence": [{"file": "src/handler.c", "line": 10, "description": "The source performs the operation without the required check."}],
    "conditions": [],
    "execution": {"attacker_perspective": "An unprivileged remote user with their own account.",
                  "payloads": ["An object identifier owned by another user."],
                  "instructions": ["Submit the identifier through the public operation."],
                  "observed_result": "The other user's object changes."},
    "remediation": {"strategy": "Check ownership before the state change."},
    "severity": {"likelihood": {"score": "medium", "reason": "The operation is directly reachable."},
                 "impact": {"score": "medium", "reason": "The attacker changes one protected object."},
                 "overall_severity": "medium"},
    "confidence": {"score": "high", "reason": "The source path and result were reproduced."},
}


@pytest.mark.skipif(not NODE, reason="Node.js ausente")
def test_windows_safe_wrapper_validates_findings(tmp_path):
    good = tmp_path / "findings.json"
    good.write_text(json.dumps([CF_CONFIRMED]), encoding="utf-8")
    r = subprocess.run([NODE, str(WRAPPER), "findings", str(good)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0 and "PASS: 1 findings valid" in r.stdout, r.stderr
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps([{**CF_CONFIRMED, "severity": None}]), encoding="utf-8")
    r = subprocess.run([NODE, str(WRAPPER), "findings", str(bad)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 1 and "FAIL" in r.stderr


@pytest.mark.skipif(not NODE, reason="Node.js ausente")
def test_windows_safe_wrapper_rejects_bad_input(tmp_path):
    big = tmp_path / "big.json"
    big.write_bytes(b"[" + b" " * (5 * 1024 * 1024 + 10) + b"]")
    utf = tmp_path / "utf.json"
    utf.write_bytes(b'["\xff"]')
    for f in (big, utf, tmp_path):
        r = subprocess.run([NODE, str(WRAPPER), "ledger", str(f)], capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 1, f
    empty = tmp_path / "ledger.json"
    empty.write_text("[]", encoding="utf-8")
    r = subprocess.run([NODE, str(WRAPPER), "ledger", str(empty)], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
