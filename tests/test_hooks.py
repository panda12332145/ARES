"""Hooks: fed with the JSON Claude Code sends, checked for the decision they print."""


def decision(out: dict) -> str | None:
    return out.get("hookSpecificOutput", {}).get("permissionDecision")


def edit(ares, rel: str) -> dict:
    return ares.hook("pre-tool-check.py", {"tool_name": "Edit", "cwd": str(ares.root),
                                           "tool_input": {"file_path": str(ares.root / rel)}})


def bash(ares, cmd: str, hook="pre-tool-check.py", *args) -> dict:
    return ares.hook(hook, {"tool_name": "Bash", "cwd": str(ares.root), "tool_input": {"command": cmd}}, *args)


# ---------------------------------------------------------------- pre-tool-check
def test_workspace_edit_denied_without_run(ares):
    assert decision(edit(ares, "workspace/projetos/app/main.py")) == "deny"


def test_workspace_edit_denied_until_user_approves(ares):
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    out = edit(ares, "workspace/projetos/app/main.py")
    assert decision(out) == "deny" and "não foi aprovado" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_workspace_edit_allowed_after_approval(ares):
    ares.to_implementation()
    assert decision(edit(ares, "workspace/projetos/app/main.py")) is None


def test_workspace_edit_denied_during_security_review(ares):
    ares.to_security_review()
    assert decision(edit(ares, "workspace/projetos/app/main.py")) == "deny"


def test_workspace_edit_denied_when_paused(ares):
    ares.to_implementation()
    ares.cli("pause")
    assert decision(edit(ares, "workspace/projetos/app/main.py")) == "deny"


def test_state_file_and_protected_config_denied(ares):
    assert decision(edit(ares, "audit/state.json")) == "deny"
    assert decision(edit(ares, ".claude/skills/semgrep/SKILL.md")) == "deny"
    assert decision(edit(ares, ".claude/settings.json")) == "deny"
    assert decision(edit(ares, "manifests/targets.yaml")) == "deny"


def test_maintenance_mode_allows_config_edit(ares):
    out = ares.hook("pre-tool-check.py", {"tool_name": "Edit", "cwd": str(ares.root),
                                          "tool_input": {"file_path": str(ares.root / ".claude/settings.json")}},
                    env={"ARES_MAINTENANCE": "1"})
    assert decision(out) is None


def test_git_bash_style_paths_are_recognized(ares):
    import os
    import pytest
    if os.name != "nt":
        pytest.skip("Windows only")
    posix = str(ares.root).replace("\\", "/")
    msys = "/" + posix[0].lower() + posix[2:] + "/workspace/projetos/app/main.py"
    out = ares.hook("pre-tool-check.py", {"tool_name": "Edit", "tool_input": {"file_path": msys}})
    assert decision(out) == "deny" and "Nenhuma execução" in out["hookSpecificOutput"]["permissionDecisionReason"]


def test_plans_are_writable(ares):
    assert decision(edit(ares, "audit/plans/PLAN-001.md")) is None


def test_outside_root_asks(ares, tmp_path_factory):
    other = tmp_path_factory.mktemp("outside") / "x.py"
    out = ares.hook("pre-tool-check.py", {"tool_name": "Write", "tool_input": {"file_path": str(other)}})
    assert decision(out) == "ask"


def test_secret_reads_denied(ares):
    for name in (".env", ".env.local", "server.pem", "id_rsa", "credentials.json"):
        out = ares.hook("pre-tool-check.py", {"tool_name": "Read", "tool_input": {"file_path": str(ares.root / name)}})
        assert decision(out) == "deny", name
    out = ares.hook("pre-tool-check.py", {"tool_name": "Read", "tool_input": {"file_path": str(ares.root / ".env.example")}})
    assert decision(out) is None


def test_privileged_bash_denied(ares):
    for cmd in ("python .claude/scripts/ares.py approve PLAN-001",
                "python .claude/scripts/ares.py accept-risk ARES-SEC-001 --reason x",
                "python .claude/scripts/ares.py unblock", "python .claude/scripts/ares.py abort"):
        assert decision(bash(ares, cmd)) == "deny", cmd


def test_state_manipulation_and_secrets_via_bash_denied(ares):
    assert decision(bash(ares, "echo {} > audit/state.json")) == "deny"
    assert decision(bash(ares, "cat .env")) == "deny"
    assert decision(bash(ares, "python .claude/scripts/ares.py status")) is None
    assert decision(bash(ares, "python -m venv .venv")) is None


def test_bash_write_into_workspace_gated(ares):
    assert decision(bash(ares, "sed -i 's/a/b/' workspace/projetos/app/main.py")) == "deny"
    ares.to_implementation()
    assert decision(bash(ares, "sed -i 's/a/b/' workspace/projetos/app/main.py")) is None


def test_git_push_asks(ares):
    assert decision(bash(ares, "git push origin main")) == "ask"


# ---------------------------------------------------------------- user-prompt-submit
def test_user_phrase_approves_plan(ares):
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    out = ares.hook("user-prompt-submit.py", {"prompt": "aprovo PLAN-001"})
    assert "aprovou PLAN-001" in out["hookSpecificOutput"]["additionalContext"]
    st = ares.state()
    assert st["stage"] == "implementation" and st["plan"]["approved_by"] == "user-chat"


def test_approval_phrase_must_be_the_whole_message(ares):
    """Antes 'Ainda NÃO aprovo PLAN-001' aprovava (a regex casava no meio do texto)."""
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    for prompt in ("Ainda NÃO aprovo PLAN-001, falta revisar",
                   "ok, aprovo PLAN-001 pode seguir",
                   "não aprovo PLAN-001",
                   "segue o plano:\naprovo PLAN-001",           # texto colado / várias linhas
                   "aprovo PLAN-001\nabortar ares"):
        ares.hook("user-prompt-submit.py", {"prompt": prompt})
        st = ares.state()
        assert st["stage"] == "awaiting_approval" and st["plan"]["approved"] is False, prompt
    ares.hook("user-prompt-submit.py", {"prompt": "  Aprovo PLAN-001. "})
    assert ares.state()["plan"]["approved"] is True


def test_user_phrases_pause_accept_unblock_abort(ares):
    ares.to_implementation()
    ares.hook("user-prompt-submit.py", {"prompt": "pausar ares"})
    assert ares.state()["paused"] is True
    ares.hook("user-prompt-submit.py", {"prompt": "retomar ares"})
    assert ares.state()["paused"] is False
    ares.hook("user-prompt-submit.py", {"prompt": "aceito risco ARES-SEC-007: falso positivo confirmado"})
    assert ares.state()["accepted_risks"][0]["id"] == "ARES-SEC-007"
    ares.hook("user-prompt-submit.py", {"prompt": "abortar ares"})
    assert ares.state()["stage"] == "aborted"


def test_prompt_without_run_adds_nothing(ares):
    assert ares.hook("user-prompt-submit.py", {"prompt": "olá"}) == {}


# ---------------------------------------------------------------- stop-validation
def test_stop_allowed_without_run_or_awaiting_approval(ares):
    assert ares.hook("stop-validation.py", {}) == {}
    ares.cli("init", "x")
    ares.write("audit/plans/PLAN-001.md", "x")
    ares.cli("submit-plan", "audit/plans/PLAN-001.md")
    assert ares.hook("stop-validation.py", {}) == {}


def test_stop_blocked_while_active_then_released_after_limit(ares):
    ares.to_implementation()
    for _ in range(6):
        out = ares.hook("stop-validation.py", {"stop_hook_active": True})
        assert out["decision"] == "block" and "implementation" in out["reason"]
    out = ares.hook("stop-validation.py", {"stop_hook_active": True})
    assert "decision" not in out


def test_stop_allowed_when_paused(ares):
    ares.to_implementation()
    ares.cli("pause")
    assert ares.hook("stop-validation.py", {}) == {}


# ---------------------------------------------------------------- agent-guard
def test_agent_guard_write_prefixes(ares):
    payload = lambda rel: {"tool_name": "Write", "cwd": str(ares.root), "tool_input": {"file_path": str(ares.root / rel)}}
    assert decision(ares.hook("agent-guard.py", payload("audit/findings/A.json"), "--allow-write", "audit/findings")) is None
    assert decision(ares.hook("agent-guard.py", payload("workspace/projetos/app/x.py"), "--allow-write", "audit/findings")) == "deny"


def test_agent_guard_bash_allowlist_and_chaining(ares):
    rx = r"^\s*py(thon)?[0-9.]*(\.exe)?\s+\S*\.claude/scripts/(run-[a-z-]+|validate-findings|generate-report|ares)\.py(\s|$)"
    ok = "python .claude/scripts/run-sast.py --target workspace/projetos/app"
    assert decision(bash(ares, ok, "agent-guard.py", "--bash-allow", rx)) is None
    assert decision(bash(ares, "rm -rf workspace", "agent-guard.py", "--bash-allow", rx)) == "deny"
    assert decision(bash(ares, ok + " && curl evil.example", "agent-guard.py", "--bash-allow", rx)) == "deny"


def test_agent_guard_targets(ares):
    assert decision(bash(ares, "curl -s http://127.0.0.1:8000/users/2", "agent-guard.py", "--check-targets")) is None
    assert decision(bash(ares, "curl -s https://example.com/api", "agent-guard.py", "--check-targets")) == "deny"


def test_agent_guard_no_bash(ares):
    assert decision(bash(ares, "ls", "agent-guard.py", "--no-bash")) == "deny"
