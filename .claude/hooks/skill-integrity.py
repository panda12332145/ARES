"""SessionStart: confere as skills de terceiros contra manifests/skills-lock.yaml (sha256 por arquivo),
verifica as ferramentas registradas e injeta o status do ARES no contexto.

Também pode ser rodado à mão:  python .claude/hooks/skill-integrity.py --check   (exit 1 se divergir)
"""
from __future__ import annotations

import hashlib
import importlib.util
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


def verify_library() -> list[str]:
    """Biblioteca .claude/skills-library contra manifests/skills-catalog.json (via build-catalog.py, só leitura)."""
    script = Path(__file__).resolve().parents[1] / "scripts" / "build-catalog.py"
    if not script.exists():
        return []
    spec = importlib.util.spec_from_file_location("ares_build_catalog", script)
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    if not mod.CATALOG.exists():
        return ["manifests/skills-catalog.json ausente — rode build-catalog.py build"]
    return mod.verify()


def tools_status() -> list[str]:
    """Cada seção 'nome:' com um 'path:' em qualquer linha dentro dela (antes o ZAP ficava de fora, pois 'status'
    vinha antes de 'path')."""
    if not TOOLS.exists():
        return ["tools-registry.yaml ausente — rode install-tools.ps1"]
    missing, section = [], None
    for line in TOOLS.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^(\w+):\s*$", line):
            section = m.group(1)
        elif re.match(r"^\S", line):
            section = None
        elif section and (m := re.match(r"^\s+path:\s*'([^']+)'", line)):
            if not Path(m.group(1)).exists():
                missing.append(f"{section} não encontrado em {m.group(1)}")
    return missing


def main() -> int:
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    check_only = "--check" in sys.argv
    if not check_only:
        read_input()
    problems = verify()
    lib_problems = verify_library()
    if check_only:
        allp = problems + [f"biblioteca: {p}" for p in lib_problems]
        print("\n".join(allp) if allp else "OK: skills do núcleo conferem com o lock e a biblioteca com o catálogo")
        return 1 if allp else 0
    lines = []
    if problems:
        lines.append("ATENÇÃO — skills de terceiros divergem do lock (possível alteração não revisada). "
                     "Não use as skills afetadas até o usuário revisar:")
        lines += [f"  - {p}" for p in problems[:20]]
    else:
        lines.append("Skills de terceiros íntegras (conferem com manifests/skills-lock.yaml).")
    if lib_problems:
        lines.append(f"ATENÇÃO — biblioteca de skills diverge do catálogo ({len(lib_problems)} problema(s)). "
                     "Não injete as skills afetadas em subagentes até o usuário revisar:")
        lines += [f"  - {p}" for p in lib_problems[:20]]
    else:
        lines.append("Biblioteca de skills íntegra (confere com manifests/skills-catalog.json).")
    for t in tools_status():
        lines.append(f"Ferramenta: {t}")
    lines.append(core.status_text(core.load_state()))
    context("SessionStart", "[ARES]\n" + "\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
