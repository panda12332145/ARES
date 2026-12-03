"""PreToolUse guard for ARES (roda para TODAS as ferramentas: matcher ".*").

- Edit/Write em workspace/projetos/** só com plano APROVADO e etapa implementation/testing/remediation.
- Protege o próprio ARES (.claude/, manifests/, tests/, CLAUDE.md, .mcp.json, audit/history/) — exceto
  com ARES_MAINTENANCE=1. O estado (audit/state.json) nunca é editável por ferramenta.
- O plano aprovado fica travado (não pode ser reescrito depois do "aprovo PLAN-NNN").
- Nega leitura de segredos (.env, chaves, credenciais) por Read, Grep (path/glob) e Glob (pattern).
- Nega comandos privilegiados (aprovar, aceitar risco, desbloquear, abortar, pausar, retomar, trocar o modo de
  aprovação, init --force), chamadas diretas ao ares_core, sessões aninhadas do `claude` e manipulação direta do
  estado — em QUALQUER ferramenta que execute comando (Bash, PowerShell, MCP de terminal, Monitor...).
- Modo de aprovação (escolhido pelo USUÁRIO no chat: 'modo automatico' | 'modo manual'):
  manual = instalação de pacotes e `docker run` pedem confirmação; o resto segue o fluxo normal de permissões.
  auto   = o que passou por todas as regras acima é LIBERADO sem pergunta (edição no projeto e em audit/, leitura,
           comandos, instalações). Continuam perguntando: `git push` e escrita fora da pasta do ARES.
  As negações acima valem igual nos dois modos.

Os hooks são uma barreira forte, não absoluta: um processo com execução arbitrária como o mesmo usuário do SO
ainda pode contornar regex. A trilha em audit/history registra tudo.
"""
from __future__ import annotations

import re

from _hooklib import (ROOT, SECRET_IN_CMD, WRITE_OP, core, is_offensive_skill_path, is_secret_glob, is_secret_path,
                      is_under, maintenance, norm, offensive_allowed, pre_tool, read_input, rel_to_root)

EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
READ_TOOLS = {"Read", "NotebookRead", "Grep", "Glob"}

# prefixos (relativos à raiz do ARES) que só o usuário / sessão de manutenção altera
PROTECTED = (".claude/", "manifests/", "tests/", "audit/history/", "CLAUDE.md", "CLAUDE.local.md", ".mcp.json",
             "install-tools.ps1", "requirements.txt", "pytest.ini", ".gitattributes", ".gitignore")
PROTECTED_EXEMPT = (".claude/worktrees/",)  # worktrees de agentes isolados
STATE_FILES = ("audit/state.json", "audit/hook-state.json")

_VERBS = r"(approve|accept-risk|accept_risk|unblock|abort|pause|resume|set_paused|set-mode|set_approval_mode)"
PRIVILEGED = re.compile(rf"ares\.py\W+{_VERBS}\b", re.IGNORECASE)
PRIVILEGED_LOOSE = re.compile(rf"\bares(\.py|_core)\b.*\b{_VERBS}\b|\b{_VERBS}\b.*\bares(\.py|_core)\b",
                              re.IGNORECASE | re.DOTALL)
INIT_FORCE = re.compile(r"ares\.py\W+init\b.*--force", re.IGNORECASE | re.DOTALL)
CORE_DIRECT = re.compile(r"\bares_core\b.*\b(_move|save_state|save_hook_state|STATE_FILE|_atomic_write)\b",
                         re.IGNORECASE | re.DOTALL)
NESTED_CLAUDE = re.compile(r"(^|[\s;&|(`])claude(\.exe|\.cmd|\.ps1)?\s+(-p|--print|-c|--continue|-r|--resume|"
                           r"--dangerously|--permission-mode|--settings|--plugin-dir)", re.IGNORECASE)
STATE_IN_CMD = re.compile(r"(state\.json|hook-state\.json|skills-lock\.yaml|skills-catalog\.json|core-lock\.json)",
                          re.IGNORECASE)
WORKSPACE_IN_CMD = re.compile(r"workspace[\\/]+projetos", re.IGNORECASE)
# Instalação de pacotes e containers: pergunta no modo manual, liberado no automático. (Antes eram regras "ask" do
# settings.json, que nenhum hook consegue dispensar; por isso a decisão passou para cá.)
INSTALL = re.compile(r"\b(pip3?|uv\s+pip|python[\w.]*(\.exe)?\s+-m\s+pip|npm|pnpm|yarn|bun)\s+(install|add|i)\b"
                     r"|\bdocker\s+run\b", re.IGNORECASE)
GIT_PUSH = re.compile(r"\bgit\s+push\b", re.IGNORECASE)

Decision = "tuple[str, str] | None"


def _deobfuscate(cmd: str) -> str:
    """Remove aspas, acentos graves, ^ (cmd) e concatenação "a"+"b" para pegar 'ares.py "approve"' etc."""
    s = re.sub(r"[\"'`^]", "", cmd)
    return re.sub(r"\s*\+\s*", "", s)


def can_edit_workspace(st: dict | None) -> tuple[bool, str]:
    if st is None:
        return False, "Nenhuma execução ARES ativa. Inicie com /ares <pedido> e aprove o plano antes de alterar código."
    if not st["plan"]["approved"]:
        return False, (f"Plano {st['plan']['id'] or '(ainda não gerado)'} não foi aprovado. "
                       + (core.NEXT_STEP["choose_mode"] if st.get("approval_mode") not in core.APPROVAL_MODES else
                          "Apresente o plano e aguarde o usuário digitar 'aprovo PLAN-NNN'."))
    if st.get("paused"):
        return False, "Execução ARES pausada pelo usuário ('retomar ares' para continuar)."
    if st["stage"] not in core.EDIT_STAGES:
        return False, (f"Etapa atual '{st['stage']}' não permite alterar código "
                       f"(permitido em: {', '.join(sorted(core.EDIT_STAGES))}). Próximo passo: {core.NEXT_STEP[st['stage']]}")
    if why := core.plan_tampered(st):
        return False, f"Integridade do plano: {why}. Reapresente o plano ao usuário."
    return True, ""


def auto_active(st: dict | None) -> bool:
    """Modo automático escolhido pelo usuário, com execução viva e não pausada."""
    return core.is_auto(st) and not st.get("paused") and st["stage"] not in core.TERMINAL


def is_protected(rel: str) -> bool:
    if any(rel.startswith(e) for e in PROTECTED_EXEMPT):
        return False
    return any(rel.startswith(f) or rel == f.rstrip("/") for f in PROTECTED)


def locked_plans(st: dict | None) -> set[str]:
    if not st:
        return set()
    out = set()
    if st["plan"].get("approved") and st["plan"].get("path"):
        out.add(st["plan"]["path"])
    out |= {r["path"] for r in st.get("remediation_plans", []) if r.get("path")}
    return out


def check_edit(path_str: str, cwd: str, st: dict | None) -> Decision:
    if not path_str:
        return None
    p = norm(path_str, cwd)
    rel = rel_to_root(p)
    if rel is None:
        # fora do ARES: pergunta nos dois modos (o automático vale só para a pasta governada)
        return ("ask", f"Arquivo fora da pasta ARES ({p}). Confirme se esta alteração é desejada.")
    if any(rel.lower() == s for s in STATE_FILES):
        return ("deny", "O estado do ARES só é alterado pelo controlador (python .claude/scripts/ares.py ...).")
    if is_protected(rel) and not maintenance():
        return ("deny", f"'{rel}' faz parte da configuração protegida do ARES. Alterações só pelo usuário "
                        "(ou em sessão de manutenção com ARES_MAINTENANCE=1).")
    if rel in locked_plans(st):
        return ("deny", f"'{rel}' é um plano já aprovado/registrado e está travado. Para mudar, escreva um NOVO "
                        "PLAN-NNN e submeta para nova aprovação do usuário.")
    if is_under(p, core.WORKSPACE):
        ok, why = can_edit_workspace(st)
        if not ok:
            return ("deny", why)
    # everything else (audit/**, workspace allowed) -> fluxo normal de permissão (ou liberado no modo automático)
    return None


def check_read(path_str: str, cwd: str, st: dict | None, pattern: str = "") -> Decision:
    if path_str:
        p = norm(path_str, cwd)
        if is_secret_path(p):
            return ("deny", f"Leitura de segredo bloqueada pelo ARES ({p.name}). "
                            "Use .env.example ou variáveis fictícias.")
        if is_offensive_skill_path(p) and not offensive_allowed(st):
            return ("deny", "Skill OFENSIVA (skills-library/cybersecurity/offensive/): só pode ser carregada num run "
                            "de auditoria cybersec/completa ativo (ares.py init ... --mode audit-cybersec|audit-full), "
                            "contra alvo de manifests/targets.yaml. Para análise defensiva, use as skills de "
                            "appsec/defensive/compliance.")
    if pattern and is_secret_glob(pattern):
        return ("deny", f"Busca por arquivo de segredo bloqueada pelo ARES (padrão '{pattern}').")
    return None


def check_command(cmd: str, st: dict | None) -> Decision:
    flat = _deobfuscate(cmd)
    if (PRIVILEGED.search(cmd) or PRIVILEGED.search(flat) or PRIVILEGED_LOOSE.search(flat)
            or INIT_FORCE.search(flat)):
        return ("deny", "Comando privilegiado: somente o usuário escolhe o modo, aprova plano, aceita risco, "
                        "desbloqueia, pausa, retoma, aborta ou descarta uma execução (digitando no chat, ex.: "
                        "'modo automatico' ou 'aprovo PLAN-001').")
    if CORE_DIRECT.search(flat):
        return ("deny", "Chamada direta ao ares_core bloqueada: use 'python .claude/scripts/ares.py <subcomando>'.")
    if NESTED_CLAUDE.search(cmd):
        return ("deny", "Abrir outra sessão do Claude a partir desta não é permitido no ARES "
                        "(ela poderia aplicar frases do usuário no lugar dele).")
    if STATE_IN_CMD.search(flat) and not maintenance():
        return ("deny", "Não manipule o estado/lock/catálogo do ARES diretamente. Use 'python .claude/scripts/ares.py status' "
                        "ou 'python .claude/scripts/build-catalog.py check'.")
    if SECRET_IN_CMD.search(cmd):
        return ("deny", "Comando referencia arquivo de segredo (.env/chave). Bloqueado pelo ARES.")
    if WRITE_OP.search(cmd):
        norm_cmd = cmd.replace("\\", "/")
        if any(f.rstrip("/") in norm_cmd for f in PROTECTED if f not in (".gitignore", ".gitattributes")) \
                and not maintenance():
            return ("deny", "Escrita em configuração protegida do ARES via shell bloqueada.")
        if WORKSPACE_IN_CMD.search(cmd):
            ok, why = can_edit_workspace(st)
            if not ok:
                return ("deny", why)
    if GIT_PUSH.search(cmd):
        # publica fora da máquina: pergunta nos dois modos
        return ("ask", "git push publica código fora da máquina. Confirme.")
    if INSTALL.search(cmd) and not auto_active(st):
        return ("ask", "Instalação de pacote/container (modo manual). Confirme. "
                       "No modo automático o ARES instala sem perguntar.")
    return None


def decide(data: dict) -> Decision:
    tool = data.get("tool_name", "")
    ti = data.get("tool_input") or {}
    cwd = data.get("cwd") or str(ROOT)
    st = core.load_state()
    if tool in EDIT_TOOLS:
        dec = check_edit(ti.get("file_path") or ti.get("notebook_path") or "", cwd, st)
    elif tool in ("Read", "NotebookRead"):
        dec = check_read(ti.get("file_path") or ti.get("notebook_path") or "", cwd, st)
    elif tool == "Grep":
        dec = check_read(ti.get("path") or "", cwd, st, ti.get("glob") or "")
    elif tool == "Glob":
        dec = check_read(ti.get("path") or "", cwd, st, ti.get("pattern") or "")
    elif isinstance(ti.get("command"), str):
        # Bash, PowerShell, mcp__terminal__run_in_terminal, Monitor e qualquer outra ferramenta que execute comando
        dec = check_command(ti["command"], st)
    else:
        return None
    if dec is None and auto_active(st):
        return ("allow", f"ARES {st['run_id']}: modo automático escolhido pelo usuário.")
    return dec


def main() -> None:
    dec = decide(read_input())
    if dec:
        pre_tool(*dec)


if __name__ == "__main__":
    main()
