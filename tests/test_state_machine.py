"""State machine of the ARES controller."""
from conftest import review

HIGH = {"id": "ARES-SEC-001", "severity": "high", "status": "open"}
LOW = {"id": "ARES-SEC-002", "severity": "low", "status": "open"}


def test_init_starts_in_planning(ares):
    r = ares.cli("init", "API de usuários")
    assert r.returncode == 0
    assert ares.state()["stage"] == "planning"


def test_second_init_refused_while_active(ares):
    ares.cli("init", "a")
    r = ares.cli("init", "b")
    assert r.returncode == 2 and "Já existe execução ativa" in r.stderr


def test_submit_plan_requires_existing_file_with_id(ares):
    ares.cli("init", "x")
    assert ares.cli("submit-plan", "audit/plans/PLAN-009.md").returncode == 2
    ares.write("audit/plans/plano.md", "x")
    assert "PLAN-NNN" in ares.cli("submit-plan", "audit/plans/plano.md").stderr


def test_claude_cannot_advance_past_approval(ares):
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    r = ares.cli("advance", "--to", "implementation")
    assert r.returncode == 2 and "Só o usuário" in r.stderr
    assert ares.state()["plan"]["approved"] is False


def test_approve_wrong_plan_id_fails(ares):
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    assert ares.cli("approve", "PLAN-002").returncode == 2


def test_invalid_transition_rejected(ares):
    ares.to_implementation()
    r = ares.cli("advance", "--to", "final_review")
    assert r.returncode == 2 and "Transição inválida" in r.stderr


def test_tests_passed_requires_evidence(ares):
    ares.to_implementation()
    ares.cli("advance", "--to", "testing")
    assert ares.cli("record-tests", "--result", "passed").returncode == 2
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/nao-existe").returncode == 2


def test_failed_tests_return_to_implementation(ares):
    ares.to_implementation()
    ares.cli("advance", "--to", "testing")
    assert ares.cli("record-tests", "--result", "failed").returncode == 0
    assert ares.state()["stage"] == "implementation"


def test_clean_review_goes_to_final_review(ares):
    ares.to_security_review()
    ares.write("audit/findings/REVIEW-001.json", review([LOW]))
    assert ares.cli("record-review", "audit/findings/REVIEW-001.json").returncode == 0
    assert ares.state()["stage"] == "final_review"


def test_high_finding_opens_remediation_cycle(ares):
    ares.to_security_review()
    ares.write("audit/findings/REVIEW-001.json", review([HIGH]))
    ares.cli("record-review", "audit/findings/REVIEW-001.json")
    st = ares.state()
    assert st["stage"] == "remediation" and st["cycle"] == 1 and st["open_blocking"] == ["ARES-SEC-001"]


def test_remediation_requires_plan_before_retest(ares):
    test_high_finding_opens_remediation_cycle(ares)
    r = ares.cli("advance", "--to", "testing")
    assert r.returncode == 2 and "plano de remediação" in r.stderr
    ares.write("audit/plans/PLAN-002-REMEDIATION.md", "x")
    assert ares.cli("submit-plan", "audit/plans/PLAN-002-REMEDIATION.md").returncode == 0
    assert ares.cli("advance", "--to", "testing").returncode == 0


def test_cycle_limit_blocks(ares):
    ares.to_security_review()
    ares.write("audit/findings/REVIEW-001.json", review([HIGH]))
    for cycle in range(1, 6):
        ares.cli("record-review", "audit/findings/REVIEW-001.json")
        assert ares.state()["stage"] == "remediation" and ares.state()["cycle"] == cycle
        ares.write(f"audit/plans/PLAN-{cycle + 1:03d}-REMEDIATION.md", "x")
        ares.cli("submit-plan", f"audit/plans/PLAN-{cycle + 1:03d}-REMEDIATION.md")
        ares.cli("advance", "--to", "testing")
        ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/x")
    ares.cli("record-review", "audit/findings/REVIEW-001.json")
    st = ares.state()
    assert st["stage"] == "blocked" and st["cycle"] == 5


def test_blocked_unblock_and_accept_risk(ares):
    test_cycle_limit_blocks(ares)
    assert ares.cli("accept-risk", "ARES-SEC-001", "--reason", "mitigado no WAF").returncode == 0
    st = ares.state()
    assert st["stage"] == "final_review" and st["open_blocking"] == []


def test_final_approval_requires_no_blocking_and_green_tests(ares):
    test_clean_review_goes_to_final_review(ares)
    assert ares.cli("record-final", "--verdict", "approved").returncode == 0
    assert ares.state()["stage"] == "done"


def test_final_rejection_opens_cycle(ares):
    test_clean_review_goes_to_final_review(ares)
    ares.cli("record-final", "--verdict", "rejected")
    assert ares.state()["stage"] == "remediation" and ares.state()["cycle"] == 1


def test_accepted_findings_do_not_block(ares):
    ares.to_security_review()
    ares.cli("accept-risk", "ARES-SEC-001", "--reason", "aceito")
    ares.write("audit/findings/REVIEW-001.json", review([HIGH]))
    ares.cli("record-review", "audit/findings/REVIEW-001.json")
    assert ares.state()["stage"] == "final_review"
