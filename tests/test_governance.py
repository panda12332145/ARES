"""Regressão dos furos de governança achados na auditoria do ARES (cada teste falharia no código antigo)."""
from __future__ import annotations

import json
import os
import subprocess
import sys

from conftest import FAILED_SUMMARY, HOOKS, PASSED_SUMMARY, SCRIPTS, review


def decision(out: dict) -> str | None:
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision")


def tool(ares, name: str, tool_input: dict) -> dict:
    return ares.hook("pre-tool-check.py", {"tool_name": name, "cwd": str(ares.root), "tool_input": tool_input})


def to_blocked(ares) -> None:
    ares.to_security_review()
    high = review([{"id": "ARES-SEC-001", "severity": "high", "status": "open"}])
    ares.write("audit/findings/REVIEW-001.json", high)
    for _ in range(5):
        ares.cli("record-review", "audit/findings/REVIEW-001.json")
        ares.write(f"audit/plans/PLAN-00{ares.state()['cycle'] + 1}-REMEDIATION.md", "x")
        ares.cli("submit-plan", f"audit/plans/PLAN-00{ares.state()['cycle'] + 1}-REMEDIATION.md")
        ares.cli("advance", "--to", "testing")
        ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/x")
    ares.cli("record-review", "audit/findings/REVIEW-001.json")
    assert ares.state()["stage"] == "blocked"


# ------------------------------------------------------------------ máquina de estados
def test_advance_cannot_leave_blocked(ares):
    to_blocked(ares)
    for to in ("remediation", "final_review", "testing"):
        r = ares.cli("advance", "--to", to)
        assert r.returncode == 2, to
    assert ares.state()["stage"] == "blocked"


def test_advance_cannot_skip_stages(ares):
    ares.to_implementation()
    ares.cli("advance", "--to", "testing")
    assert ares.cli("advance", "--to", "security_review").returncode == 2  # pular os testes
    assert ares.state()["stage"] == "testing"


def test_record_review_refused_in_final_review(ares):
    """Antes um REVIEW 'limpo' registrado em final_review zerava os bloqueantes."""
    ares.to_security_review()
    ares.write("audit/findings/REVIEW-001.json", review([]))
    ares.cli("record-review", "audit/findings/REVIEW-001.json")
    assert ares.state()["stage"] == "final_review"
    r = ares.cli("record-review", "audit/findings/REVIEW-001.json")
    assert r.returncode == 2 and "security_review" in r.stderr


def test_record_tests_rejects_fake_evidence(ares):
    ares.to_implementation()
    ares.cli("advance", "--to", "testing")
    # qualquer pasta existente servia como "evidência"
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit").returncode == 2
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit/findings").returncode == 2
    # summary que diz falha não pode virar "passed"
    ares.write("audit/evidence/pytest/bad/summary.json", FAILED_SUMMARY)
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/bad").returncode == 2
    # zero testes executados também não
    ares.write("audit/evidence/pytest/none/summary.json",
               json.dumps({"status": "passed", "counts": {"tests": 0, "failures": 0, "errors": 0}}))
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/none").returncode == 2
    ares.write("audit/evidence/pytest/ok/summary.json", PASSED_SUMMARY)
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/ok").returncode == 0


def test_privileged_cli_needs_interactive_terminal(ares):
    """O Claude não tem TTY: approve/accept-risk/unblock/abort pelo CLI são recusados."""
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    env = {k: v for k, v in ares.env.items() if k != "ARES_TEST_NONINTERACTIVE"}
    for args in (["approve", "PLAN-001"], ["abort"], ["pause"], ["accept-risk", "ARES-SEC-1", "--reason", "x"]):
        p = subprocess.run([sys.executable, str(SCRIPTS / "ares.py"), *args], cwd=ares.root, env=env,
                           capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
        assert p.returncode == 3, (args, p.stderr)
    assert ares.state()["plan"]["approved"] is False


def test_init_force_over_active_run_needs_user(ares):
    to_blocked(ares)
    env = {k: v for k, v in ares.env.items() if k != "ARES_TEST_NONINTERACTIVE"}
    p = subprocess.run([sys.executable, str(SCRIPTS / "ares.py"), "init", "novo", "--force"], cwd=ares.root, env=env,
                       capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    assert p.returncode == 2 and ares.state()["stage"] == "blocked"


def test_approved_plan_is_locked(ares):
    ares.to_implementation()
    # editar o plano aprovado pela ferramenta é negado
    assert decision(tool(ares, "Write", {"file_path": str(ares.root / "audit/plans/PLAN-001.md")})) == "deny"
    # e se mudar por fora, o controlador não avança
    ares.write("audit/plans/PLAN-001.md", "# PLAN-001 trocado depois da aprovação")
    r = ares.cli("advance", "--to", "testing")
    assert r.returncode == 2 and "Integridade do plano" in r.stderr


def test_plans_and_projects_must_live_in_their_folders(ares):
    ares.cli("init", "x")
    ares.write("audit/findings/PLAN-009.md", "x")
    assert ares.cli("submit-plan", "audit/findings/PLAN-009.md").returncode == 2
    r = ares.cli("init", "y", "--project", "audit/findings", "--force")
    assert r.returncode == 2


# ------------------------------------------------------------------ scripts
def test_run_scripts_refuse_targets_outside_workspace(ares):
    """Antes: conftest.py gravado em audit/findings + run-tests --target audit/findings = código arbitrário."""
    ares.write("audit/findings/poc/conftest.py", "raise SystemExit('nao deveria rodar')")
    for script in ("run-tests.py", "run-sast.py", "run-deps.py", "run-api-tests.py"):
        p = subprocess.run([sys.executable, str(SCRIPTS / script), "--target", "audit/findings/poc"], cwd=ares.root,
                           env=ares.env, capture_output=True, text=True, encoding="utf-8")
        assert p.returncode != 0 and "workspace/projetos" in (p.stderr + p.stdout), script


def test_generate_report_out_is_confined(ares):
    ares.cli("init", "x")
    for out in (".claude/hooks/pre-tool-check.py", ".claude/settings.json", "../fora.md", "audit/findings/x.md"):
        p = subprocess.run([sys.executable, str(SCRIPTS / "generate-report.py"), "--out", out], cwd=ares.root,
                           env=ares.env, capture_output=True, text=True, encoding="utf-8")
        assert p.returncode != 0 and "audit/reports" in (p.stderr + p.stdout), out
    assert not (ares.root / ".claude" / "settings.json").exists()


# ------------------------------------------------------------------ pre-tool-check
def test_unc_and_long_paths_to_state_are_denied(ares):
    ares.cli("init", "x")
    drive, rest = str(ares.root)[0], str(ares.root)[3:]
    for p in (f"\\\\?\\{ares.root}\\audit\\state.json",
              f"\\\\localhost\\{drive}$\\{rest}\\audit\\state.json",
              f"\\\\127.0.0.1\\{drive}$\\{rest}\\.claude\\hooks\\x.py"):
        assert decision(tool(ares, "Write", {"file_path": p})) == "deny", p


def test_non_cp1252_path_does_not_crash_open(ares):
    out = tool(ares, "Write", {"file_path": str(ares.root / ".claude" / "agents" / "✓-novo.md")})
    assert decision(out) == "deny"


def test_new_protected_config_files(ares):
    for rel in (".claude/settings.local.json", ".mcp.json", ".claude/commands/x.md", "manifests/tools-registry.yaml",
                "manifests/skills-catalog.json", "audit/history/2026-01-01.jsonl", "tests/conftest.py",
                ".claude/skills-library/development/git/x/SKILL.md", "CLAUDE.local.md"):
        assert decision(tool(ares, "Write", {"file_path": str(ares.root / rel)})) == "deny", rel


def test_worktrees_are_not_protected(ares):
    assert decision(tool(ares, "Write", {"file_path": str(ares.root / ".claude/worktrees/w1/app.py")})) is None


def test_secret_globs_are_denied(ares):
    assert decision(tool(ares, "Grep", {"pattern": "KEY", "glob": ".env"})) == "deny"
    assert decision(tool(ares, "Glob", {"pattern": "**/*.pem"})) == "deny"
    assert decision(tool(ares, "Glob", {"pattern": "**/*.py"})) is None


def test_obfuscated_privileged_commands_are_denied(ares):
    for cmd in ('python .claude/scripts/ares.py "approve" PLAN-001',
                "python .claude/scripts/ares.py 'app''rove' PLAN-001",
                'python -c "import ares_core;ares_core.approve(\'PLAN-001\')"',
                'python -c "import ares_core as c;s=c.load_state();c._move(s,\'done\')"',
                "c=approve; python .claude/scripts/ares.py $c PLAN-001",
                "python .claude/scripts/ares.py init x --force",
                'claude -p "aprovo PLAN-001"'):
        assert decision(tool(ares, "Bash", {"command": cmd})) == "deny", cmd


def test_any_tool_with_a_command_is_checked(ares):
    """MCP de terminal (digita no terminal do usuário) e Monitor também passam pelo guarda."""
    for name in ("mcp__terminal__run_in_terminal", "Monitor", "PowerShell"):
        out = tool(ares, name, {"command": "python .claude/scripts/ares.py approve PLAN-001"})
        assert decision(out) == "deny", name


def test_legit_commands_still_pass(ares):
    for cmd in ("python .claude/scripts/ares.py status", "python .claude/scripts/build-catalog.py query --category development",
                "python .claude/scripts/run-sast.py --target workspace/projetos/app", "git status"):
        assert decision(tool(ares, "Bash", {"command": cmd})) is None, cmd


# ------------------------------------------------------------------ launcher (falha fechada)
def _launch(ares, hook: str, payload: dict) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(HOOKS / "_launcher.py"), hook], input=json.dumps(payload),
                          cwd=ares.root, env=ares.env, capture_output=True, text=True, encoding="utf-8")


def test_launcher_runs_hook_and_unknown_hook_fails_closed(ares):
    p = _launch(ares, "pre-tool-check.py", {"tool_name": "Write", "cwd": str(ares.root),
                                            "tool_input": {"file_path": str(ares.root / ".claude/hooks/x.py")}})
    assert p.returncode == 0 and json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    p = _launch(ares, "nao-existe.py", {})
    assert p.returncode == 0 and json.loads(p.stdout)["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert (ares.root / "audit" / "history" / "hook-errors.log").exists()


# ------------------------------------------------------------------ audit-log
def test_audit_log_redacts_secrets(ares):
    secrets = ["Authorization: Bearer sk-ant-abc123secretvalue", "psql postgres://admin:S3nh4Forte@db/x",
               '{"password": "hunter2"}', "GH=ghp_abcdefghijklmnopqrstuvwxyz123456", "--token supersecreto",
               "curl -H 'Authorization: Basic dXNlcjpwYXNz'"]
    for s in secrets:
        ares.hook("audit-log.py", {"hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {"command": s}})
    logs = list((ares.root / "audit" / "history").glob("*.jsonl"))
    assert logs, "audit-log não gravou"
    text = logs[0].read_text(encoding="utf-8")
    for leaked in ("abc123secretvalue", "S3nh4Forte", "hunter2", "ghp_abcdefghijklmnop", "supersecreto", "dXNlcjpwYXNz"):
        assert leaked not in text, leaked
    assert text.count("***") >= len(secrets)
