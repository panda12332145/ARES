"""Stop hook: não deixa o Claude encerrar com etapas obrigatórias pendentes.

Libera o encerramento quando: não há execução, etapa não é ativa (planning, awaiting_approval,
blocked, done, aborted), execução pausada, ou após MAX_CONSECUTIVE bloqueios na mesma etapa
(evita loop; o Claude Code também corta após 8).
"""
from __future__ import annotations

from _hooklib import core, emit, read_input

MAX_CONSECUTIVE = 6


def main() -> None:
    read_input()
    st = core.load_state()
    if not st or st.get("paused") or st["stage"] not in core.ACTIVE_STAGES:
        return
    hs = core.load_hook_state()
    key = f"{st['run_id']}:{st['stage']}:{st['cycle']}"
    count = hs.get("stop_blocks", {}).get(key, 0)
    if count >= MAX_CONSECUTIVE:
        emit({"systemMessage": f"ARES: {MAX_CONSECUTIVE} tentativas de encerrar na etapa '{st['stage']}'. "
                               "Liberado; verifique o estado com ares.py status."})
        return
    hs["stop_blocks"] = {key: count + 1}
    core.save_hook_state(hs)
    emit({"decision": "block",
          "reason": (f"ARES {st['run_id']} ainda está na etapa '{st['stage']}' (ciclo {st['cycle']}/{st['max_cycles']}). "
                     f"Próximo passo: {core.NEXT_STEP[st['stage']]} "
                     "Se precisar de uma decisão do usuário, explique-a claramente; ele pode digitar 'pausar ares'.")})


if __name__ == "__main__":
    main()
