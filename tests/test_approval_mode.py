"""Modo de aprovação (automático x manual), escolhido pelo usuário no início de cada execução."""
from conftest import PASSED_SUMMARY, review

HIGH = {"id": "ARES-SEC-001", "severity": "high", "status": "open"}


def decision(out: dict) -> str | None:
    return out.get("hookSpecificOutput", {}).get("permissionDecision")


def prompt(ares, text: str) -> dict:
    return ares.hook("user-prompt-submit.py", {"prompt": text})


def bash(ares, cmd: str) -> dict:
    return ares.hook("pre-tool-check.py", {"tool_name": "Bash", "cwd": str(ares.root), "tool_input": {"command": cmd}})


def edit(ares, rel: str) -> dict:
    return ares.hook("pre-tool-check.py", {"tool_name": "Edit", "cwd": str(ares.root),
                                           "tool_input": {"file_path": str(ares.root / rel)}})


def start(ares, mode: str | None = None):
    """init sem escolher o modo; opcionalmente o usuário digita a frase no chat."""
    ares.default_mode = None
    assert ares.cli("init", "pedido").returncode == 0
    if mode:
        prompt(ares, f"modo {mode}")


def submit(ares, n: int = 1):
    ares.write(f"audit/plans/PLAN-00{n}.md", f"# PLAN-00{n}")
    return ares.cli("submit-plan", f"audit/plans/PLAN-00{n}.md")


def to_security_review(ares):
    assert ares.cli("advance", "--to", "testing").returncode == 0
    ares.write("audit/evidence/pytest/x/summary.json", PASSED_SUMMARY)
    assert ares.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/x").returncode == 0


# ---------------------------------------------------------------- escolha do modo
def test_init_leaves_mode_unchosen_and_status_asks_for_it(ares):
    start(ares)
    assert ares.state()["approval_mode"] is None
    out = ares.cli("status").stdout
    assert "NÃO ESCOLHIDO" in out and "modo automatico" in out


def test_submit_plan_refused_until_user_chooses(ares):
    start(ares)
    r = submit(ares)
    assert r.returncode == 2 and "Modo de aprovação ainda não escolhido" in r.stderr
    assert ares.state()["stage"] == "planning"


def test_user_phrase_sets_mode_with_or_without_accent(ares):
    start(ares)
    out = prompt(ares, "modo automático")
    assert ares.state()["approval_mode"] == "auto"
    assert "MODO AUTOMÁTICO" in out["hookSpecificOutput"]["additionalContext"]
    prompt(ares, "Modo Manual.")
    assert ares.state()["approval_mode"] == "manual"
    prompt(ares, "modo automatico")
    assert ares.state()["approval_mode"] == "auto"


def test_mode_phrase_only_counts_alone(ares):
    start(ares)
    prompt(ares, "não quero modo automatico ainda")
    prompt(ares, "modo automatico\nfaça X")
    assert ares.state()["approval_mode"] is None


def test_claude_cannot_set_mode_by_shell(ares):
    start(ares)
    assert decision(bash(ares, "python .claude/scripts/ares.py set-mode auto")) == "deny"
    assert decision(bash(ares, 'python .claude/scripts/ares.py "set-mode" auto')) == "deny"
    assert decision(bash(ares, "python -c \"import ares_core; ares_core.set_approval_mode('auto')\"")) == "deny"


def test_cli_set_mode_needs_real_console(ares):
    start(ares)
    env = {k: v for k, v in ares.env.items() if k != "ARES_TEST_NONINTERACTIVE"}
    import subprocess
    import sys
    from conftest import SCRIPTS
    r = subprocess.run([sys.executable, str(SCRIPTS / "ares.py"), "set-mode", "auto"], cwd=ares.root, env=env,
                       capture_output=True, text=True, encoding="utf-8", stdin=subprocess.DEVNULL)
    assert r.returncode == 3
    assert ares.state()["approval_mode"] is None


# ---------------------------------------------------------------- automático
def test_auto_mode_approves_plan_on_submit(ares):
    start(ares, "automatico")
    assert submit(ares).returncode == 0
    st = ares.state()
    assert st["stage"] == "implementation"
    assert st["plan"]["approved"] is True and st["plan"]["approved_by"] == "auto-mode"
    assert "aprovado automaticamente" in ares.cli("status").stdout


def test_switching_to_auto_approves_pending_plan(ares):
    start(ares, "manual")
    submit(ares)
    assert ares.state()["stage"] == "awaiting_approval"
    prompt(ares, "modo automatico")
    st = ares.state()
    assert st["stage"] == "implementation" and st["plan"]["approved_by"] == "auto-mode"


def test_auto_mode_accepts_remaining_blockers_at_cycle_limit(ares):
    start(ares, "automatico")
    ares.cli("init", "x")  # nada: init recusado com execução ativa
    st = ares.state()
    assert st["approval_mode"] == "auto"
    submit(ares)
    to_security_review(ares)
    # força o limite: max_cycles 5 -> percorre os ciclos com o mesmo crítico/alto
    for cyc in range(1, 7):
        ares.write(f"audit/findings/REVIEW-{cyc:03d}.json", review([HIGH], f"REVIEW-{cyc:03d}"))
        assert ares.cli("record-review", f"audit/findings/REVIEW-{cyc:03d}.json").returncode == 0
        st = ares.state()
        if st["stage"] != "remediation":
            break
        ares.write(f"audit/plans/PLAN-1{cyc:02d}-REMEDIATION.md", "x")
        assert ares.cli("submit-plan", f"audit/plans/PLAN-1{cyc:02d}-REMEDIATION.md").returncode == 0
        to_security_review(ares)
    assert st["stage"] == "final_review"
    assert st["open_blocking"] == []
    assert [r["id"] for r in st["accepted_risks"]] == ["ARES-SEC-001"]
    assert st["accepted_risks"][0]["by"] == "auto-mode"
    assert "riscos aceitos automaticamente" in ares.cli("status").stdout


def test_manual_mode_still_blocks_at_cycle_limit(ares):
    ares.to_security_review()  # fixture padrão = manual
    st = None
    for cyc in range(1, 8):
        ares.write(f"audit/findings/REVIEW-{cyc:03d}.json", review([HIGH], f"REVIEW-{cyc:03d}"))
        ares.cli("record-review", f"audit/findings/REVIEW-{cyc:03d}.json")
        st = ares.state()
        if st["stage"] != "remediation":
            break
        ares.write(f"audit/plans/PLAN-1{cyc:02d}-REMEDIATION.md", "x")
        ares.cli("submit-plan", f"audit/plans/PLAN-1{cyc:02d}-REMEDIATION.md")
        to_security_review(ares)
    assert st["stage"] == "blocked"


def test_switching_to_auto_resolves_block(ares):
    ares.to_security_review()
    ares.cli("record-review", "audit/findings/none.json")  # ignora erro
    for cyc in range(1, 8):
        ares.write(f"audit/findings/REVIEW-{cyc:03d}.json", review([HIGH], f"REVIEW-{cyc:03d}"))
        ares.cli("record-review", f"audit/findings/REVIEW-{cyc:03d}.json")
        if ares.state()["stage"] != "remediation":
            break
        ares.write(f"audit/plans/PLAN-1{cyc:02d}-REMEDIATION.md", "x")
        ares.cli("submit-plan", f"audit/plans/PLAN-1{cyc:02d}-REMEDIATION.md")
        to_security_review(ares)
    assert ares.state()["stage"] == "blocked"
    prompt(ares, "modo automatico")
    st = ares.state()
    assert st["stage"] == "final_review" and st["open_blocking"] == []


# ---------------------------------------------------------------- permissões no hook
def test_auto_mode_allows_without_prompt(ares):
    start(ares, "automatico")
    submit(ares)
    assert decision(edit(ares, "workspace/projetos/app/main.py")) == "allow"
    assert decision(edit(ares, "audit/findings/REVIEW-001.json")) == "allow"
    assert decision(bash(ares, "npm install")) == "allow"
    assert decision(bash(ares, "pip install fastapi")) == "allow"
    assert decision(bash(ares, "pytest -q workspace/projetos/app")) == "allow"


def test_auto_mode_keeps_hard_blocks_and_outward_asks(ares):
    start(ares, "automatico")
    submit(ares)
    assert decision(edit(ares, "audit/state.json")) == "deny"
    assert decision(edit(ares, ".claude/settings.json")) == "deny"
    assert decision(edit(ares, "manifests/targets.yaml")) == "deny"
    assert decision(edit(ares, "audit/plans/PLAN-001.md")) == "deny"  # plano aprovado continua travado
    assert decision(ares.hook("pre-tool-check.py", {"tool_name": "Read", "cwd": str(ares.root),
                                                    "tool_input": {"file_path": str(ares.root / ".env")}})) == "deny"
    assert decision(bash(ares, "cat .env")) == "deny"
    assert decision(bash(ares, "python .claude/scripts/ares.py accept-risk ARES-SEC-001 --reason x")) == "deny"
    assert decision(bash(ares, "git push origin main")) == "ask"
    outside = ares.root.parent / "fora.txt"
    out = ares.hook("pre-tool-check.py", {"tool_name": "Write", "cwd": str(ares.root),
                                          "tool_input": {"file_path": str(outside)}})
    assert decision(out) == "ask"


def test_auto_mode_does_not_unlock_offensive_skills_outside_cyber(ares):
    start(ares, "automatico")
    out = ares.hook("pre-tool-check.py", {"tool_name": "Read", "cwd": str(ares.root), "tool_input": {
        "file_path": str(ares.root / ".claude/skills-library/cybersecurity/offensive/idor-testing/SKILL.md")}})
    assert decision(out) == "deny"


def test_auto_mode_still_needs_plan_before_editing_project(ares):
    start(ares, "automatico")
    assert decision(edit(ares, "workspace/projetos/app/main.py")) == "deny"


def test_manual_mode_asks_for_installs_and_leaves_rest_to_normal_flow(ares):
    ares.to_implementation()
    assert decision(bash(ares, "npm install")) == "ask"
    assert decision(bash(ares, "python -m pip install requests")) == "ask"
    assert decision(bash(ares, "docker run --rm alpine")) == "ask"
    assert decision(bash(ares, "pytest -q")) is None
    assert decision(edit(ares, "workspace/projetos/app/main.py")) is None


def test_paused_auto_run_stops_auto_allow(ares):
    start(ares, "automatico")
    submit(ares)
    prompt(ares, "pausar ares")
    assert decision(bash(ares, "pytest -q")) is None
    assert decision(edit(ares, "workspace/projetos/app/main.py")) == "deny"
