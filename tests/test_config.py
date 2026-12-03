"""Static checks of the ARES configuration (real repo files, read-only)."""
from __future__ import annotations

import json
import re
import subprocess
import sys

import pytest
import yaml

from conftest import HOOKS, REPO

AGENTS = sorted((REPO / ".claude" / "agents").glob("*.md"))
SKILLS_DIR = REPO / ".claude" / "skills"


def frontmatter(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    assert m, f"sem frontmatter: {path}"
    return yaml.safe_load(m.group(1))


def test_twelve_agents():
    assert len(AGENTS) == 12


@pytest.mark.parametrize("agent", AGENTS, ids=lambda p: p.stem)
def test_agent_frontmatter(agent):
    fm = frontmatter(agent)
    assert fm["name"] == agent.stem
    assert fm["description"] and fm["tools"]
    # política: teto Opus 5.5/high, piso Haiku 5.5, Sonnet 5.5 entre medium e high
    allowed = {
        "claude-opus-5-5": {"low", "medium", "high"},
        "claude-sonnet-5-5": {"medium", "high"},
        "claude-haiku-5-5": {"low", "medium", "high"},
    }
    assert fm["model"] in allowed, f"{agent.stem}: modelo fora da política ({fm['model']})"
    assert fm["effort"] in allowed[fm["model"]], f"{agent.stem}: esforço {fm['effort']} fora da faixa de {fm['model']}"
    for s in fm.get("skills", []):
        assert (SKILLS_DIR / s / "SKILL.md").exists(), f"{agent.stem}: skill inexistente {s}"


def test_registry_matches_agents():
    reg = yaml.safe_load((REPO / "manifests" / "agents-registry.yaml").read_text(encoding="utf-8"))["agents"]
    assert set(reg) == {a.stem for a in AGENTS}
    for a in AGENTS:
        fm = frontmatter(a)
        assert reg[a.stem]["skills"] == fm.get("skills", []), a.stem
        assert (reg[a.stem]["model"], reg[a.stem]["effort"]) == (fm["model"], fm["effort"]), a.stem


def test_model_mix_is_not_all_opus():
    models = [frontmatter(a)["model"] for a in AGENTS]
    assert models.count("claude-opus-5-5") <= 4, "Opus reservado para planejamento, auditoria e veredito final"


def test_routing_skills_exist():
    routes = yaml.safe_load((REPO / "manifests" / "routing.yaml").read_text(encoding="utf-8"))["routes"]
    agents = {a.stem for a in AGENTS}
    for r in routes:
        assert r["agent"] in agents
        for s in r["skills"]:
            assert (SKILLS_DIR / s / "SKILL.md").exists(), s


@pytest.mark.parametrize("skill", sorted(p.parent.name for p in SKILLS_DIR.glob("*/SKILL.md")))
def test_skill_frontmatter(skill):
    fm = frontmatter(SKILLS_DIR / skill / "SKILL.md")
    assert fm.get("name", skill) == skill
    assert fm.get("description")


def test_settings_hooks_reference_existing_files():
    s = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert s["model"] == "claude-opus-5-5" and s["effortLevel"] == "high"
    cmds = [h["command"] for ev in s["hooks"].values() for grp in ev for h in grp["hooks"]]
    assert (HOOKS / "_launcher.py").exists()
    for c in cmds:
        # bootstrap portátil: nada de $CLAUDE_PROJECT_DIR (não expande no PowerShell/cmd -> hooks inertes)
        assert "$CLAUDE_PROJECT_DIR" not in c, c
        assert "_launcher.py" in c and "CLAUDE_PROJECT_DIR" in c, c
        script = re.search(r'"\s+([\w-]+\.py)', c).group(1)
        assert (HOOKS / script).exists(), script
    # o guarda roda para TODAS as ferramentas (MCP, Glob, Monitor...), não só Edit/Bash
    assert s["hooks"]["PreToolUse"][0]["matcher"] == ".*"
    assert s["hooks"]["PostToolUse"][0]["matcher"] == ".*"


def test_vendored_skills_match_lock():
    r = subprocess.run([sys.executable, str(HOOKS / "skill-integrity.py"), "--check"], capture_output=True, text=True, encoding="utf-8")
    assert r.returncode == 0, r.stdout


def test_lock_lists_25_pinned_skills():
    lock = yaml.safe_load((REPO / "manifests" / "skills-lock.yaml").read_text(encoding="utf-8"))
    assert len(lock["skills"]) == 25
    for s in lock["skills"]:
        assert re.fullmatch(r"[0-9a-f]{40}", s["commit"]) and s["reviewed"] is True
