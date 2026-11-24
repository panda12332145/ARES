"""SessionStart: confere as skills de terceiros contra manifests/skills-lock.yaml (sha256 por arquivo),
verifica as ferramentas registradas e injeta o status do ARES no contexto.

Também pode ser rodado à mão:  python .claude/hooks/skill-integrity.py --check   (exit 1 se divergir)
"""
from __future__ import annotations

import hashlib
import re
import sys
from pathlib import Path

from _hooklib import ROOT, context, core, read_input

LOCK = ROOT / "manifests" / "skills-lock.yaml"
TOOLS = ROOT / "manifests" / "tools-registry.yaml"
SKILLS = ROOT / ".claude" / "skills"
GENERATED = {"SOURCE.md", "LICENSE.upstream"}


def parse_lock() -> dict[str, dict[str, str]]:
    skills: dict[str, dict[str, str]] = {}
    cur = None
    in_files = False
    for line in LOCK.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^  - name:\s*(\S+)", line):
            cur, in_files = m.group(1), False
            skills[cur] = {}
        elif re.match(r"^    files:\s*$", line):
            in_files = True
        elif in_files and (m := re.match(r"^      (.+):\s*([0-9a-f]{64})\s*$", line)) and cur:
            skills[cur][m.group(1)] = m.group(2)
        elif re.match(r"^    \w", line):
            in_files = False
    return skills


def verify() -> list[str]:
    problems: list[str] = []
    if not LOCK.exists():
        return ["manifests/skills-lock.yaml ausente"]
    for name, files in parse_lock().items():
        d = SKILLS / name
        if not d.is_dir():
            problems.append(f"{name}: pasta ausente")
            continue
        seen = {p.relative_to(d).as_posix() for p in d.rglob("*") if p.is_file()}
        for rel, digest in files.items():
            f = d / rel
            if not f.exists():
                problems.append(f"{name}/{rel}: ausente")
            elif hashlib.sha256(f.read_bytes()).hexdigest() != digest:
                problems.append(f"{name}/{rel}: conteúdo alterado")
        for extra in sorted(seen - set(files) - GENERATED):
            problems.append(f"{name}/{extra}: arquivo novo não registrado")
    return problems


def tools_status() -> list[str]:
    if not TOOLS.exists():
        return ["tools-registry.yaml ausente — rode install-tools.ps1"]
    missing = []
    for m in re.finditer(r"^(\w+):\s*\n\s+path:\s*'([^']+)'", TOOLS.read_text(encoding="utf-8"), re.MULTILINE):
        if not Path(m.group(2)).exists():
            missing.append(f"{m.group(1)} não encontrado em {m.group(2)}")
    return missing


def main() -> int:
    check_only = "--check" in sys.argv
    if not check_only:
        read_input()
    problems = verify()
    if check_only:
        print("\n".join(problems) if problems else "OK: todas as skills conferem com o lock")
        return 1 if problems else 0
    lines = []
    if problems:
        lines.append("ATENÇÃO — skills de terceiros divergem do lock (possível alteração não revisada). "
                     "Não use as skills afetadas até o usuário revisar:")
        lines += [f"  - {p}" for p in problems[:20]]
    else:
        lines.append("Skills de terceiros íntegras (conferem com manifests/skills-lock.yaml).")
    for t in tools_status():
        lines.append(f"Ferramenta: {t}")
    lines.append(core.status_text(core.load_state()))
    context("SessionStart", "[ARES]\n" + "\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
