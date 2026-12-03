"""Vários projetos ao mesmo tempo: uma execução por projeto, cada conversa (session_id) no seu."""
import json

S1, S2, S3 = "sessao-a", "sessao-b", "sessao-livre"
OFF = ".claude/skills-library/cybersecurity/offensive/idor-testing/SKILL.md"


def decision(out: dict) -> str | None:
    return out.get("hookSpecificOutput", {}).get("permissionDecision")


def pre(ares, sid, tool, **ti) -> dict:
    return ares.hook("pre-tool-check.py", {"session_id": sid, "tool_name": tool, "cwd": str(ares.root), "tool_input": ti})


def bash(ares, sid, cmd):
    return pre(ares, sid, "Bash", command=cmd)


def edit(ares, sid, rel):
    return pre(ares, sid, "Edit", file_path=str(ares.root / rel))


def say(ares, sid, text) -> dict:
    return ares.hook("user-prompt-submit.py", {"session_id": sid, "prompt": text})


def stop(ares, sid) -> dict:
    return ares.hook("stop-validation.py", {"session_id": sid})


def start(ares, sid, slug, mode="develop"):
    """Como o orquestrador faz: chama ares.py com --project (o hook liga a conversa) e roda o init."""
    (ares.root / "workspace" / "projetos" / slug).mkdir(parents=True, exist_ok=True)
    cmd = f"python .claude/scripts/ares.py init pedido-{slug} --mode {mode} --project workspace/projetos/{slug}"
    assert decision(bash(ares, sid, cmd)) is None
    r = ares.cli("init", f"pedido-{slug}", "--mode", mode, "--project", f"workspace/projetos/{slug}")
    assert r.returncode == 0, r.stderr


def plan(ares, slug, n=1):
    ares.write(f"audit/plans/{slug}/PLAN-00{n}.md", f"# PLAN-00{n} {slug}")
    return ares.cli("--project", slug, "submit-plan", f"audit/plans/{slug}/PLAN-00{n}.md")


def two(ares):
    ares.default_mode = None
    start(ares, S1, "alpha")
    start(ares, S2, "beta")


# ---------------------------------------------------------------- controlador
def test_two_projects_run_at_the_same_time(ares):
    two(ares)
    a, b = ares.state("alpha"), ares.state("beta")
    assert a["stage"] == b["stage"] == "planning"
    assert a["run_id"] != b["run_id"]
    assert a["project"] == "workspace/projetos/alpha" and b["slug"] == "beta"


def test_same_project_still_one_run_at_a_time(ares):
    two(ares)
    r = ares.cli("init", "outra", "--project", "workspace/projetos/alpha")
    assert r.returncode == 2 and "projeto 'alpha'" in r.stderr


def test_status_lists_all_runs_and_project_flag_selects(ares):
    two(ares)
    out = ares.cli("status").stdout
    assert "alpha" in out and "beta" in out and "2 execução" in out
    assert "projeto: beta" in ares.cli("status", "--project", "beta").stdout
    assert "projeto: alpha" in ares.cli("--project", "workspace/projetos/alpha", "status").stdout


def test_commands_without_project_are_refused_when_ambiguous(ares):
    two(ares)
    r = ares.cli("advance", "--to", "testing")
    assert r.returncode == 2 and "--project" in r.stderr


def test_plans_live_in_the_project_folder(ares):
    two(ares)
    say(ares, S1, "modo manual")
    ares.write("audit/plans/PLAN-001.md", "x")
    r = ares.cli("--project", "alpha", "submit-plan", "audit/plans/PLAN-001.md")
    assert r.returncode == 2 and "audit/plans/alpha/" in r.stderr
    ares.write("audit/plans/beta/PLAN-001.md", "x")
    r = ares.cli("--project", "alpha", "submit-plan", "audit/plans/beta/PLAN-001.md")
    assert r.returncode == 2
    assert plan(ares, "alpha").returncode == 0


def test_legacy_single_state_is_migrated(ares):
    ares.default_mode = None
    legacy = {"run_id": "ARES-2026-001", "request": "antigo", "mode": "develop", "project": "workspace/projetos/velho",
              "stage": "awaiting_approval", "paused": False, "cycle": 0, "max_cycles": 5,
              "plan": {"id": "PLAN-002", "path": "audit/plans/PLAN-002.md", "approved": False},
              "remediation_plans": [], "tests": {"last_result": None}, "reviews": [], "open_blocking": [],
              "accepted_risks": [], "final_review": {}, "history": []}
    ares.write("audit/state.json", json.dumps(legacy))
    out = ares.cli("status").stdout
    assert "projeto: velho" in out and "manual" in out
    assert not (ares.root / "audit" / "state.json").exists()
    assert ares.state("velho")["run_id"] == "ARES-2026-001"


# ---------------------------------------------------------------- frases do usuário
def test_mode_phrase_goes_to_the_conversation_project(ares):
    two(ares)
    say(ares, S1, "modo automatico")
    say(ares, S2, "modo manual")
    assert ares.state("alpha")["approval_mode"] == "auto"
    assert ares.state("beta")["approval_mode"] == "manual"


def test_approval_only_touches_its_own_project(ares):
    two(ares)
    say(ares, S1, "modo manual")
    say(ares, S2, "modo manual")
    plan(ares, "alpha")
    plan(ares, "beta")
    say(ares, S2, "aprovo PLAN-001")
    assert ares.state("beta")["stage"] == "implementation"
    assert ares.state("alpha")["stage"] == "awaiting_approval"


def test_unbound_conversation_must_name_the_project(ares):
    two(ares)
    say(ares, S1, "modo manual")
    say(ares, S2, "modo manual")
    plan(ares, "alpha")
    plan(ares, "beta")
    out = say(ares, S3, "aprovo PLAN-001")  # os dois esperam PLAN-001: ambíguo
    assert "várias execuções" in out["hookSpecificOutput"]["additionalContext"]
    assert ares.state("alpha")["stage"] == ares.state("beta")["stage"] == "awaiting_approval"
    say(ares, S3, "aprovo PLAN-001 alpha")
    assert ares.state("alpha")["stage"] == "implementation"
    assert ares.state("beta")["stage"] == "awaiting_approval"


def test_pause_and_abort_with_explicit_project(ares):
    two(ares)
    say(ares, S1, "abortar ares beta")
    assert ares.state("beta")["stage"] == "aborted"
    assert ares.state("alpha")["stage"] == "planning"


# ---------------------------------------------------------------- isolamento entre conversas
def test_each_conversation_edits_only_its_project(ares):
    two(ares)
    say(ares, S1, "modo manual")
    say(ares, S2, "modo manual")
    plan(ares, "alpha")
    plan(ares, "beta")
    say(ares, S1, "aprovo PLAN-001")
    say(ares, S2, "aprovo PLAN-001")
    assert decision(edit(ares, S1, "workspace/projetos/alpha/app.py")) is None
    assert decision(edit(ares, S2, "workspace/projetos/beta/app.py")) is None
    out = edit(ares, S1, "workspace/projetos/beta/app.py")
    assert decision(out) == "deny" and "outra" in out["hookSpecificOutput"]["permissionDecisionReason"]
    assert decision(edit(ares, S3, "workspace/projetos/alpha/app.py")) == "deny"
    assert decision(bash(ares, S2, "echo x > workspace/projetos/alpha/x.txt")) == "deny"


def test_stop_hook_only_holds_its_own_conversation(ares):
    two(ares)
    say(ares, S1, "modo automatico")
    plan(ares, "alpha")  # alpha -> implementation (etapa ativa)
    assert stop(ares, S1).get("decision") == "block"
    assert stop(ares, S2) == {}   # beta em planning: libera
    assert stop(ares, S3) == {}   # conversa sem projeto: nunca presa pela execução de outra


def test_auto_mode_is_per_project(ares):
    two(ares)
    say(ares, S1, "modo automatico")
    say(ares, S2, "modo manual")
    plan(ares, "alpha")
    assert decision(bash(ares, S1, "npm install")) == "allow"
    assert decision(bash(ares, S2, "npm install")) == "ask"
    assert decision(bash(ares, S3, "npm install")) == "ask"
    assert decision(edit(ares, S1, "workspace/projetos/alpha/x.py")) == "allow"


def test_offensive_skills_follow_the_conversation_run(ares):
    ares.default_mode = None
    start(ares, S1, "alpha", mode="audit-cybersec")
    start(ares, S2, "beta", mode="develop")
    assert decision(pre(ares, S1, "Read", file_path=str(ares.root / OFF))) is None
    assert decision(pre(ares, S2, "Read", file_path=str(ares.root / OFF))) == "deny"
    assert decision(pre(ares, S3, "Read", file_path=str(ares.root / OFF))) == "deny"


def test_conversation_state_files_are_protected(ares):
    two(ares)
    assert decision(edit(ares, S1, "audit/runs/alpha/state.json")) == "deny"
    assert decision(edit(ares, S1, f"audit/sessions/{S2}.json")) == "deny"
    assert decision(bash(ares, S1, "echo {} > audit/sessions/x.json")) == "deny"
    assert decision(bash(ares, S1, "cat audit/runs/beta/state.json")) == "deny"


def test_binding_follows_the_last_project_used(ares):
    two(ares)
    bash(ares, S1, "python .claude/scripts/ares.py --project beta status")
    out = say(ares, S1, "modo manual")
    assert ares.state("beta")["approval_mode"] == "manual"
    assert ares.state("alpha")["approval_mode"] is None
    assert "[beta]" in out["hookSpecificOutput"]["additionalContext"]
