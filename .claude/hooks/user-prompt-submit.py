"""UserPromptSubmit: the ONLY place where user decisions enter the ARES state.

Frases reconhecidas (digitadas pelo usuário no chat, SOZINHAS na mensagem, numa linha):
  modo automatico | modo manual         -> escolhe como a execução segue (automático aprova tudo sozinho)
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

# Cada frase precisa ser a MENSAGEM INTEIRA (uma linha). Antes bastava aparecer em qualquer ponto do texto:
# "Ainda NÃO aprovo PLAN-002" aprovava, assim como texto colado ou várias ações numa mensagem só.
_END = r"\s*[.!]?\s*"
APPROVE = re.compile(rf"\s*(?:aprovo|approve)\s+(PLAN-\d+){_END}", re.IGNORECASE)
ACCEPT = re.compile(r"\s*aceito\s+risco\s+(ARES-[A-Z]+-\d+)\s*[:\-]?\s*([^\r\n]*?)\s*", re.IGNORECASE)
UNBLOCK = re.compile(rf"\s*desbloquear\s+ares(?:\s*\+?\s*(\d+))?{_END}", re.IGNORECASE)
ABORT = re.compile(rf"\s*abortar\s+ares{_END}", re.IGNORECASE)
PAUSE = re.compile(rf"\s*pausar\s+ares{_END}", re.IGNORECASE)
RESUME = re.compile(rf"\s*retomar\s+ares{_END}", re.IGNORECASE)
MODE = re.compile(rf"\s*modo\s+(autom[aá]tico|auto|manual){_END}", re.IGNORECASE)
MAX_UNBLOCK = 5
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
    single_line = "\n" not in prompt.strip() and "\r" not in prompt.strip()
    try:
        if not single_line:
            pass  # frases de decisão só valem sozinhas, numa linha
        elif m := MODE.fullmatch(prompt):
            mode = "manual" if m.group(1).lower() == "manual" else "auto"
            st = core.set_approval_mode(mode, actor="user-chat")
            if mode == "auto":
                extra = (f" O plano {st['plan']['id']} foi aprovado automaticamente." if st["plan"].get("approved")
                         and st["plan"].get("approved_by") == core.AUTO_ACTOR else "")
                notes.append("O USUÁRIO escolheu o MODO AUTOMÁTICO: siga o fluxo inteiro sem pedir aprovações — "
                             "o plano é aprovado ao ser registrado (submit-plan), testes ativos contra "
                             "manifests/targets.yaml rodam sem confirmação e, no limite de ciclos, os críticos/altos "
                             "restantes são aceitos e DEVEM aparecer no relatório final. Só pare se algo exigir uma "
                             "informação que só o usuário tem." + extra)
            else:
                notes.append("O USUÁRIO escolheu o MODO MANUAL: apresente o plano e PARE até ele digitar "
                             "'aprovo PLAN-NNN'; peça confirmação antes de testes ativos; no bloqueio, ele decide.")
        elif m := APPROVE.fullmatch(prompt):
            core.approve(m.group(1).upper(), actor="user-chat")
            notes.append(f"O USUÁRIO aprovou {m.group(1).upper()}. Prossiga conforme o plano.")
        elif m := ACCEPT.fullmatch(prompt):
            reason = m.group(2).strip()[:500] or "sem justificativa informada"
            core.accept_risk(m.group(1).upper(), reason, actor="user-chat")
            notes.append(f"O USUÁRIO aceitou formalmente o risco {m.group(1).upper()}: {reason}")
        elif m := UNBLOCK.fullmatch(prompt):
            n = max(1, min(int(m.group(1) or 2), MAX_UNBLOCK))
            core.unblock(n, actor="user-chat")
            notes.append(f"O USUÁRIO desbloqueou a execução com +{n} ciclo(s) de remediação.")
        elif ABORT.fullmatch(prompt):
            core.abort(actor="user-chat")
            notes.append("O USUÁRIO abortou a execução ARES. Não altere mais nada; resuma o estado.")
        elif PAUSE.fullmatch(prompt):
            core.set_paused(True)
            notes.append("Execução ARES PAUSADA pelo usuário: não altere código até 'retomar ares'.")
        elif RESUME.fullmatch(prompt):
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
