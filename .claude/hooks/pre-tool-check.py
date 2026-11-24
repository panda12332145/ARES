"""PreToolUse guard for ARES.

- Edit/Write em workspace/projetos/** só com plano APROVADO e etapa implementation/testing/remediation.
- Protege o próprio ARES (skills, hooks, settings, lock, state) — exceto com ARES_MAINTENANCE=1.
- Nega leitura de segredos (.env, chaves, credenciais).
- Nega comandos Bash privilegiados (aprovar plano, aceitar risco, desbloquear, abortar) e
  qualquer manipulação direta do estado.
"""
from __future__ import annotations

import re

from _hooklib import (ROOT, SECRET_IN_CMD, WRITE_OP, core, is_secret_path, is_under, maintenance, norm,
                      pre_tool, read_input, rel_to_root)

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "Grep", "Glob", "NotebookRead"}

# fragments that only the user (or a maintenance session) may change
PROTECTED = (".claude/skills/", ".claude/hooks/", ".claude/agents/", ".claude/settings.json",
             ".claude/scripts/", "manifests/skills-lock.yaml", "manifests/targets.yaml", "CLAUDE.md")
STATE_FILES = ("audit/state.json", "audit/hook-state.json")
PRIVILEGED = re.compile(r"ares\.py[\"']?\s+(approve|accept-risk|unblock|abort|pause|resume)\b")
STATE_IN_CMD = re.compile(r"(state\.json|hook-state\.json|skills-lock\.yaml)", re.IGNORECASE)
WORKSPACE_IN_CMD = re.compile(r"workspace[\\/]+projetos", re.IGNORECASE)


def can_edit_workspace(st: dict | None) -> tuple[bool, str]:
    if st is None:
        return False, "Nenhuma execução ARES ativa. Inicie com /ares <pedido> e aprove o plano antes de alterar código."
    if not st["plan"]["approved"]:
        return False, (f"Plano {st['plan']['id'] or '(ainda não gerado)'} não foi aprovado pelo usuário. "
                       "Apresente o plano e aguarde o usuário digitar 'aprovo PLAN-NNN'.")
    if st.get("paused"):
        return False, "Execução ARES pausada pelo usuário ('retomar ares' para continuar)."
    if st["stage"] not in core.EDIT_STAGES:
        return False, (f"Etapa atual '{st['stage']}' não permite alterar código "
                       f"(permitido em: {', '.join(sorted(core.EDIT_STAGES))}). Próximo passo: {core.NEXT_STEP[st['stage']]}")
    return True, ""


def check_edit(path_str: str, cwd: str) -> None:
    p = norm(path_str, cwd)
    rel = rel_to_root(p)
    if rel is None:
        pre_tool("ask", f"Arquivo fora da pasta ARES ({p}). Confirme se esta alteração é desejada.")
        return
    if any(rel == s for s in STATE_FILES):
        pre_tool("deny", "O estado do ARES só é alterado pelo controlador (python .claude/scripts/ares.py ...).")
        return
    if any(rel.startswith(f) or rel == f.rstrip("/") for f in PROTECTED) and not maintenance():
        pre_tool("deny", f"'{rel}' faz parte da configuração protegida do ARES. Alterações só pelo usuário "
                         "(ou em sessão de manutenção com ARES_MAINTENANCE=1).")
        return
    if is_under(p, core.WORKSPACE):
        ok, why = can_edit_workspace(core.load_state())
        if not ok:
            pre_tool("deny", why)
            return
    # everything else (audit/**, workspace allowed) -> no decision, normal permission flow


def check_read(path_str: str, cwd: str) -> None:
    if not path_str:
        return
    p = norm(path_str, cwd)
    if is_secret_path(p):
        pre_tool("deny", f"Leitura de segredo bloqueada pelo ARES ({p.name}). Use .env.example ou variáveis fictícias.")


def check_bash(cmd: str) -> None:
    if PRIVILEGED.search(cmd):
        pre_tool("deny", "Comando privilegiado: somente o usuário aprova plano, aceita risco, desbloqueia, pausa ou aborta "
                         "(digitando no chat, ex.: 'aprovo PLAN-001').")
        return
    if STATE_IN_CMD.search(cmd) and not maintenance():
        pre_tool("deny", "Não manipule o estado/lock do ARES diretamente. Use 'python .claude/scripts/ares.py status'.")
        return
    if SECRET_IN_CMD.search(cmd):
        pre_tool("deny", "Comando referencia arquivo de segredo (.env/chave). Bloqueado pelo ARES.")
        return
    if WRITE_OP.search(cmd):
        if any(f.rstrip("/") in cmd.replace("\\", "/") for f in PROTECTED) and not maintenance():
            pre_tool("deny", "Escrita em configuração protegida do ARES via shell bloqueada.")
            return
        if WORKSPACE_IN_CMD.search(cmd):
            ok, why = can_edit_workspace(core.load_state())
            if not ok:
                pre_tool("deny", why)
                return
    if re.search(r"\bgit\s+push\b", cmd):
        pre_tool("ask", "git push publica código fora da máquina. Confirme.")


def main() -> None:
    data = read_input()
    tool = data.get("tool_name", "")
    ti = data.get("tool_input") or {}
    cwd = data.get("cwd") or str(ROOT)
    if tool in EDIT_TOOLS:
        check_edit(ti.get("file_path") or ti.get("notebook_path") or "", cwd)
    elif tool in READ_TOOLS:
        check_read(ti.get("file_path") or ti.get("path") or "", cwd)
    elif tool in ("Bash", "PowerShell"):
        check_bash(ti.get("command", ""))


if __name__ == "__main__":
    main()
