"""Stop hook: não deixa o Claude encerrar com etapas obrigatórias pendentes.

Só olha o run DESTA conversa (a conversa fica ligada ao projeto quando chama `ares.py --project X`): com vários
projetos em paralelo, uma conversa nunca fica presa pela execução de outra.
Libera o encerramento quando: a conversa não tem execução, etapa não é ativa (planning, awaiting_approval,
blocked, done, aborted), execução pausada, ou após MAX_CONSECUTIVE bloqueios na mesma etapa
(evita loop; o Claude Code também corta após 8).
"""
from __future__ import annotations

from _hooklib import core, emit, read_input, session_id

MAX_CONSECUTIVE = 6


def main() -> None:
    data = read_input()
    st = core.session_state(session_id(data))
    if not st or st.get("paused") or st["stage"] not in core.ACTIVE_STAGES:
        return
    slug = st["slug"]
    hs = core.load_hook_state(slug)
    key = f"{st['run_id']}:{st['stage']}:{st['cycle']}"
    count = hs.get("stop_blocks", {}).get(key, 0)
    if count >= MAX_CONSECUTIVE:
        emit({"systemMessage": f"ARES: {MAX_CONSECUTIVE} tentativas de encerrar na etapa '{st['stage']}'. "
                               f"Liberado; verifique o estado com ares.py --project {slug} status."})
        return
    hs["stop_blocks"] = {key: count + 1}
    core.save_hook_state(slug, hs)
    emit({"decision": "block",
          "reason": (f"ARES {st['run_id']} (projeto {slug}) ainda está na etapa '{st['stage']}' "
                     f"(ciclo {st['cycle']}/{st['max_cycles']}). Próximo passo: "
                     f"{core._fill_project(core.NEXT_STEP[st['stage']], slug)} "
                     "Se precisar de uma decisão do usuário, explique-a claramente; ele pode digitar 'pausar ares'.")})


if __name__ == "__main__":
    main()
