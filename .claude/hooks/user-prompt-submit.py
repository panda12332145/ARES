"""UserPromptSubmit: the ONLY place where user decisions enter the ARES state.

Frases reconhecidas (digitadas pelo usuário no chat, SOZINHAS na mensagem, numa linha):
  modo automatico | modo manual         -> escolhe como a execução segue (automático aprova tudo sozinho)
  aprovo PLAN-001                       -> aprova o plano pendente
  aceito risco ARES-SEC-001 <motivo>    -> aceita formalmente um achado
  desbloquear ares [+N]                 -> libera N ciclos extras de remediação (padrão 2)
  abortar ares | pausar ares | retomar ares
Vários projetos em paralelo: a frase vale para o projeto DESTA conversa (a conversa fica ligada ao projeto quando o
Claude chama `ares.py --project X`). Para outro projeto, acrescente o nome no fim: `aprovo PLAN-002 orbita-fiscal`,
`modo automatico site-novo`, `abortar ares site-novo` (no `aceito risco`, o texto depois do ID é o motivo).
Sem conversa ligada: `aprovo PLAN-NNN` procura o único run esperando aquele plano; as demais, o único run ativo.
Também injeta o status do run desta conversa no contexto e, em pedidos de análise de segurança, lembra que a skill
security-audit (Cloudflare) é obrigatória.
"""
from __future__ import annotations

import re

from _hooklib import context, core, read_input, session_id

# Cada frase precisa ser a MENSAGEM INTEIRA (uma linha). Antes bastava aparecer em qualquer ponto do texto:
# "Ainda NÃO aprovo PLAN-002" aprovava, assim como texto colado ou várias ações numa mensagem só.
_END = r"\s*[.!]?\s*"
_PROJ = r"(?:\s+(?:no\s+|na\s+|em\s+|projeto\s+)?([A-Za-z0-9][A-Za-z0-9._-]*))?"  # projeto opcional no fim
APPROVE = re.compile(rf"\s*(?:aprovo|approve)\s+(PLAN-\d+){_PROJ}{_END}", re.IGNORECASE)
ACCEPT = re.compile(r"\s*aceito\s+risco\s+(ARES-[A-Z]+-\d+)\s*[:\-]?\s*([^\r\n]*?)\s*", re.IGNORECASE)
UNBLOCK = re.compile(rf"\s*desbloquear\s+ares(?:\s*\+?\s*(\d+))?{_PROJ}{_END}", re.IGNORECASE)
ABORT = re.compile(rf"\s*abortar\s+ares{_PROJ}{_END}", re.IGNORECASE)
PAUSE = re.compile(rf"\s*pausar\s+ares{_PROJ}{_END}", re.IGNORECASE)
RESUME = re.compile(rf"\s*retomar\s+ares{_PROJ}{_END}", re.IGNORECASE)
MODE = re.compile(rf"\s*modo\s+(autom[aá]tico|auto|manual){_PROJ}{_END}", re.IGNORECASE)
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


def target(sid: str | None, explicit: str | None, plan_id: str | None = None) -> str:
    """Projeto em que a frase do usuário vale. Levanta AresError se não der para saber sem adivinhar."""
    if explicit:
        slug = core.slug_of(explicit)
        if core.load_state(slug) is None:
            raise core.AresError(f"Não há execução no projeto '{slug}'.")
        return slug
    if slug := core.session_slug(sid):
        return slug
    act = core.active_states()
    if plan_id:
        waiting = [s for s in act if s["stage"] == "awaiting_approval" and s["plan"].get("id") == plan_id]
        if len(waiting) == 1:
            return waiting[0]["slug"]
    if len(act) == 1:
        return act[0]["slug"]
    if not act:
        raise core.AresError("Nenhuma execução ARES ativa.")
    raise core.AresError("Há várias execuções ativas e esta conversa não está ligada a nenhuma. Repita a frase com o "
                         "projeto no fim, por exemplo: 'aprovo PLAN-001 " + act[0]["slug"] + "'. Ativas: "
                         + ", ".join(f"{s['slug']} ({s['stage']})" for s in act))


def apply(prompt: str, sid: str | None, notes: list[str]) -> None:
    if m := MODE.fullmatch(prompt):
        slug = core.select(target(sid, m.group(2)))
        mode = "manual" if m.group(1).lower() == "manual" else "auto"
        st = core.set_approval_mode(mode, actor="user-chat")
        if mode == "auto":
            extra = (f" O plano {st['plan']['id']} foi aprovado automaticamente." if st["plan"].get("approved")
                     and st["plan"].get("approved_by") == core.AUTO_ACTOR else "")
            notes.append(f"[{slug}] O USUÁRIO escolheu o MODO AUTOMÁTICO: siga o fluxo inteiro sem pedir aprovações — "
                         "o plano é aprovado ao ser registrado (submit-plan), testes ativos contra "
                         "manifests/targets.yaml rodam sem confirmação e, no limite de ciclos, os críticos/altos "
                         "restantes são aceitos e DEVEM aparecer no relatório final. Só pare se algo exigir uma "
                         "informação que só o usuário tem." + extra)
        else:
            notes.append(f"[{slug}] O USUÁRIO escolheu o MODO MANUAL: apresente o plano e PARE até ele digitar "
                         "'aprovo PLAN-NNN'; peça confirmação antes de testes ativos; no bloqueio, ele decide.")
    elif m := APPROVE.fullmatch(prompt):
        pid = m.group(1).upper()
        slug = core.select(target(sid, m.group(2), plan_id=pid))
        core.approve(pid, actor="user-chat")
        notes.append(f"[{slug}] O USUÁRIO aprovou {pid}. Prossiga conforme o plano.")
    elif m := ACCEPT.fullmatch(prompt):
        slug = core.select(target(sid, None))
        reason = m.group(2).strip()[:500] or "sem justificativa informada"
        core.accept_risk(m.group(1).upper(), reason, actor="user-chat")
        notes.append(f"[{slug}] O USUÁRIO aceitou formalmente o risco {m.group(1).upper()}: {reason}")
    elif m := UNBLOCK.fullmatch(prompt):
        slug = core.select(target(sid, m.group(2)))
        n = max(1, min(int(m.group(1) or 2), MAX_UNBLOCK))
        core.unblock(n, actor="user-chat")
        notes.append(f"[{slug}] O USUÁRIO desbloqueou a execução com +{n} ciclo(s) de remediação.")
    elif m := ABORT.fullmatch(prompt):
        slug = core.select(target(sid, m.group(1)))
        core.abort(actor="user-chat")
        notes.append(f"[{slug}] O USUÁRIO abortou a execução ARES. Não altere mais nada; resuma o estado.")
    elif m := PAUSE.fullmatch(prompt):
        slug = core.select(target(sid, m.group(1)))
        core.set_paused(True)
        notes.append(f"[{slug}] Execução ARES PAUSADA pelo usuário: não altere código até 'retomar ares'.")
    elif m := RESUME.fullmatch(prompt):
        slug = core.select(target(sid, m.group(1)))
        core.set_paused(False)
        notes.append(f"[{slug}] Execução ARES retomada pelo usuário.")
    else:
        return
    if sid and slug:
        core.bind_session(sid, slug)  # a frase do usuário também liga a conversa ao projeto


def main() -> None:
    data = read_input()
    prompt = str(data.get("prompt", ""))
    sid = session_id(data)
    notes: list[str] = []
    single_line = "\n" not in prompt.strip() and "\r" not in prompt.strip()
    if single_line:  # frases de decisão só valem sozinhas, numa linha
        try:
            apply(prompt, sid, notes)
        except core.AresError as e:
            notes.append(f"Comando do usuário não aplicado: {e}")
        finally:
            core.select(None)

    if SECURITY.search(prompt):
        notes.append(SECURITY_NOTE)

    st = core.session_state(sid)
    if st and st["stage"] not in core.TERMINAL:
        notes.append(core.status_text(st))
    elif len(core.active_states()) > 1 and not core.session_slug(sid):
        notes.append(core.overview_text())
    if notes:
        context("UserPromptSubmit", "[ARES]\n" + "\n".join(notes))


if __name__ == "__main__":
    main()
