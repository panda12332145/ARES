"""UserPromptSubmit: the ONLY place where user decisions enter the ARES state.

Frases reconhecidas (digitadas pelo usuário no chat):
  aprovo PLAN-001                       -> aprova o plano pendente
  aceito risco ARES-SEC-001 <motivo>    -> aceita formalmente um achado
  desbloquear ares [+N]                 -> libera N ciclos extras de remediação (padrão 2)
  abortar ares | pausar ares | retomar ares
Também injeta o status atual do ARES no contexto quando há execução ativa e, em pedidos de análise de
segurança, lembra que a skill security-audit (Cloudflare) é obrigatória.
"""
from __future__ import annotations

import re

from _hooklib import context, core, read_input

APPROVE = re.compile(r"\b(?:aprovo|approve|/ares-approve)\s+(PLAN-\d+)\b", re.IGNORECASE)
ACCEPT = re.compile(r"\baceito\s+risco\s+(ARES-[A-Z]+-\d+)\b\s*[:\-]?\s*(.*)", re.IGNORECASE | re.DOTALL)
UNBLOCK = re.compile(r"\bdesbloquear\s+ares\b(?:\s*\+?\s*(\d+))?", re.IGNORECASE)
ABORT = re.compile(r"\babortar\s+ares\b", re.IGNORECASE)
PAUSE = re.compile(r"\bpausar\s+ares\b", re.IGNORECASE)
RESUME = re.compile(r"\bretomar\s+ares\b", re.IGNORECASE)
SECURITY = re.compile(
    r"(seguran[çc]a|security|vulnerab|pentest|pen[\s-]?test|auditori|\baudit|ares-review|owasp|cwe-|exploit|"
    r"inje[çc][ãa]o|injection|\bxss\b|\bcsrf\b|\bssrf\b|\bidor\b|\bbola\b|\bsast\b|\bdast\b|semgrep|codeql|"
    r"\bzap\b|amea[çc]a|threat|cve-)",
    re.IGNORECASE)
SECURITY_NOTE = ("Pedido de análise de segurança: carregue e siga a skill OBRIGATÓRIA `security-audit` (Cloudflare): "
                 "fronteira de confiança + resultado observado por candidato, validação adversarial, needs-validation "
                 "sem severidade, âncoras de severidade, menor correção na fonte. Modo guidance por padrão; modo "
                 "full audit só se o usuário pedir auditoria completa.")


def main() -> None:
    data = read_input()
    prompt = str(data.get("prompt", ""))
    notes: list[str] = []
    try:
        if m := APPROVE.search(prompt):
            core.approve(m.group(1).upper(), actor="user-chat")
            notes.append(f"O USUÁRIO aprovou {m.group(1).upper()}. Prossiga para a implementação conforme o plano.")
        if m := ACCEPT.search(prompt):
            reason = m.group(2).strip()[:500] or "sem justificativa informada"
            core.accept_risk(m.group(1).upper(), reason, actor="user-chat")
            notes.append(f"O USUÁRIO aceitou formalmente o risco {m.group(1).upper()}: {reason}")
        if m := UNBLOCK.search(prompt):
            core.unblock(int(m.group(1) or 2), actor="user-chat")
            notes.append("O USUÁRIO desbloqueou a execução com ciclos extras de remediação.")
        if ABORT.search(prompt):
            core.abort(actor="user-chat")
            notes.append("O USUÁRIO abortou a execução ARES. Não altere mais nada; resuma o estado.")
        if PAUSE.search(prompt):
            core.set_paused(True)
            notes.append("Execução ARES PAUSADA pelo usuário: não altere código até 'retomar ares'.")
        if RESUME.search(prompt):
            core.set_paused(False)
            notes.append("Execução ARES retomada pelo usuário.")
    except core.AresError as e:
        notes.append(f"Comando do usuário não aplicado: {e}")

    if SECURITY.search(prompt):
        notes.append(SECURITY_NOTE)

    st = core.load_state()
    if st and st["stage"] not in core.TERMINAL:
        notes.append(core.status_text(st))
    if notes:
        context("UserPromptSubmit", "[ARES]\n" + "\n".join(notes))


if __name__ == "__main__":
    main()
