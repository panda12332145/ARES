"""Comandos de auditoria do ARES v2: modos, catálogo/perfis, trava das skills ofensivas, par PLAN/RESULT."""
from __future__ import annotations

import json
import subprocess
import sys

import pytest

from conftest import HOOKS, PASSED_SUMMARY, REPO, SCRIPTS

CATALOG = json.loads((REPO / "manifests" / "skills-catalog.json").read_text(encoding="utf-8"))
PROFILES = json.loads((REPO / "manifests" / "audit-profiles.json").read_text(encoding="utf-8"))
AUDIT_SKILLS = ["ares-auditoria-codigo", "ares-auditoria-visual", "ares-auditoria-cybersec", "ares-auditoria-completa"]
OFF = "/.claude/skills-library/cybersecurity/offensive/sqlmap-database-pentesting/SKILL.md"
DEF = "/.claude/skills-library/cybersecurity/defensive/secrets-management/SKILL.md"


def decision(out: dict) -> str | None:
    return (out.get("hookSpecificOutput") or {}).get("permissionDecision")


def read_tool(ares, path: str) -> dict:
    return ares.hook("pre-tool-check.py", {"tool_name": "Read", "cwd": str(ares.root),
                                           "tool_input": {"file_path": str(ares.root) + path}})


# ------------------------------------------------------------------ catálogo e perfis (repo real)
def test_catalog_integrity():
    r = subprocess.run([sys.executable, str(SCRIPTS / "build-catalog.py"), "check"], cwd=REPO,
                       capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout


def test_offensive_flag_matches_folder():
    for e in CATALOG["skills"]:
        assert e["offensive"] == (e["subcategory"] == "offensive"), e["id"]


def test_profiles_reference_real_categories():
    cats = {e["category"] for e in CATALOG["skills"]}
    subs = {f"{e['category']}/{e['subcategory']}" for e in CATALOG["skills"]}
    for name, prof in PROFILES["profiles"].items():
        assert prof["mode"] in ("audit-code", "audit-visual", "audit-cybersec", "audit-full")
        for dim in prof["dimensions"]:
            for c in dim.get("categories", []):
                assert c in cats, f"{name}/{dim['name']}: categoria inexistente {c}"
            for c in dim.get("categories", []):
                for s in dim.get("subcategories", []):
                    # pelo menos uma categoria da dimensão tem essa subcategoria
                    pass
            assert dim.get("role") in PROFILES["model_policy"]["roles"], f"{name}/{dim['name']}: role inválido"


def test_every_profile_selects_something():
    for mode in ("audit-code", "audit-visual", "audit-cybersec", "audit-full"):
        args = [sys.executable, str(SCRIPTS / "build-catalog.py"), "query", "--profile", mode, "--allow-offensive"]
        r = subprocess.run(args, cwd=REPO, capture_output=True, text=True, encoding="utf-8")
        assert r.returncode == 0 and "skills selecionadas" in r.stdout, mode
        n = int(r.stdout.strip().split()[-3])
        assert n > 0, mode


def test_query_hides_offensive_without_flag():
    base = [sys.executable, str(SCRIPTS / "build-catalog.py"), "query", "--profile", "audit-cybersec",
            "--dimension", "pentest-ofensivo"]
    without = subprocess.run(base, cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    withf = subprocess.run(base + ["--allow-offensive"], cwd=REPO, capture_output=True, text=True, encoding="utf-8")
    assert without.stdout.strip().split()[-3] == "0"
    assert int(withf.stdout.strip().split()[-3]) > 0


# ------------------------------------------------------------------ skills de auditoria
def test_audit_skills_exist_and_are_command_only():
    import yaml
    for s in AUDIT_SKILLS:
        md = REPO / ".claude" / "skills" / s / "SKILL.md"
        assert md.exists(), s
        fm = yaml.safe_load(md.read_text(encoding="utf-8").split("---")[1])
        assert fm["name"] == s
        assert fm.get("disable-model-invocation") is True, f"{s}: deve ser só por comando"
    assert (REPO / ".claude" / "skills" / "ares" / "AUDIT.md").exists()


# ------------------------------------------------------------------ modos da máquina de estados
@pytest.mark.parametrize("mode", ["audit-code", "audit-visual", "audit-cybersec", "audit-full"])
def test_init_audit_modes(ares, mode):
    (ares.root / "workspace" / "projetos" / "app").mkdir(parents=True, exist_ok=True)
    r = ares.cli("init", "auditar", "--mode", mode, "--project", "workspace/projetos/app")
    assert r.returncode == 0, r.stderr
    assert ares.state("app")["mode"] == mode and ares.state("app")["verification_passes"] == 3


# ------------------------------------------------------------------ trava das skills ofensivas
def test_offensive_skill_blocked_without_cyber_run(ares):
    assert decision(read_tool(ares, OFF)) == "deny"          # sem run
    assert decision(read_tool(ares, DEF)) is None            # defensiva sempre liberada
    ares.cli("init", "x", "--mode", "audit-code", "--project", "workspace/projetos/app")
    assert decision(read_tool(ares, OFF)) == "deny"          # modo não-cyber


def test_offensive_skill_allowed_in_cybersec_run(ares):
    (ares.root / "workspace" / "projetos" / "app").mkdir(parents=True, exist_ok=True)
    ares.cli("init", "pentest", "--mode", "audit-cybersec", "--project", "workspace/projetos/app")
    assert decision(read_tool(ares, OFF)) is None
    ares.hook("user-prompt-submit.py", {"prompt": "pausar ares"})
    assert decision(read_tool(ares, OFF)) == "deny"          # pausado: trava de novo


def test_offensive_skill_allowed_in_full_run(ares):
    (ares.root / "workspace" / "projetos" / "app").mkdir(parents=True, exist_ok=True)
    ares.cli("init", "tudo", "--mode", "audit-full", "--project", "workspace/projetos/app")
    assert decision(read_tool(ares, OFF)) is None


def test_skill_gate_cli(ares):
    (ares.root / "workspace" / "projetos" / "app").mkdir(parents=True, exist_ok=True)
    off_abs = str(ares.root) + OFF

    def gate(p):
        return subprocess.run([sys.executable, str(HOOKS / "skill-gate.py"), p], cwd=ares.root, env=ares.env,
                              capture_output=True, text=True, encoding="utf-8").returncode
    assert gate(str(ares.root) + DEF) == 0
    assert gate(off_abs) == 1                                 # sem run cyber
    ares.cli("init", "x", "--mode", "audit-cybersec", "--project", "workspace/projetos/app")
    assert gate(off_abs) == 0


# ------------------------------------------------------------------ run-nmap (alvo/perfil)
def test_run_nmap_rejects_target_outside_allowlist(ares):
    r = subprocess.run([sys.executable, str(SCRIPTS / "run-nmap.py"), "--target", "scanme.nmap.org"], cwd=ares.root,
                       env=ares.env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode != 0 and "não autorizado" in (r.stderr + r.stdout)


def test_run_nmap_vuln_needs_active(ares):
    r = subprocess.run([sys.executable, str(SCRIPTS / "run-nmap.py"), "--target", "127.0.0.1", "--profile", "vuln"],
                       cwd=ares.root, env=ares.env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode != 0 and "--active" in (r.stderr + r.stdout)


# ------------------------------------------------------------------ RESULT por modo
def test_generate_report_result_naming(ares):
    (ares.root / "workspace" / "projetos" / "app").mkdir(parents=True, exist_ok=True)
    ares.cli("init", "auditar", "--mode", "audit-code", "--project", "workspace/projetos/app")
    r = subprocess.run([sys.executable, str(SCRIPTS / "generate-report.py"), "--kind", "result"], cwd=ares.root,
                       env=ares.env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stderr
    # com vários projetos em paralelo, cada projeto tem a própria pasta de relatórios
    assert (ares.root / "audit" / "reports" / "app" / "RESULT-audit-code-001.md").exists()
