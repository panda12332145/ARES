"""Porteiro das skills ofensivas (CLI de conferência; a imposição em tempo real é feita pelo pre-tool-check).

Uso:
  python .claude/hooks/skill-gate.py <caminho-da-skill-ou-SKILL.md>
Sai 0 se a skill pode ser usada agora (modo do run atual), 1 se é ofensiva e está bloqueada, 2 em erro.
Serve para o orquestrador conferir antes de injetar uma skill num subagente, e para os testes.
"""
from __future__ import annotations

import sys
from pathlib import Path

from _hooklib import core, is_offensive_skill_path, norm, offensive_allowed


def main() -> int:
    if len(sys.argv) < 2:
        print("uso: skill-gate.py <caminho-da-skill>", file=sys.stderr)
        return 2
    p = norm(sys.argv[1])
    if not is_offensive_skill_path(p):
        print(f"OK (não ofensiva): {p}")
        return 0
    st = core.load_state()
    if offensive_allowed(st):
        print(f"OK (modo {st.get('mode') if st else '-'} permite ofensivas): {p}")
        return 0
    print(f"BLOQUEADA (ofensiva fora de audit-cybersec/audit-full): {p}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
