"""Launcher dos hooks do ARES — chamado pelo comando de bootstrap do settings.json:

    python -c "<bootstrap>" <hook>.py [args...]

Por que existe: o comando antigo, python "$CLAUDE_PROJECT_DIR/.claude/hooks/x.py", depende do SHELL expandir a
variável. No PowerShell e no cmd ela não expande; o Python tentava abrir C:\\.claude\\hooks\\x.py, saía com código 1
(= "erro não bloqueante" para o Claude Code) e TODA a governança falhava aberta: nada era negado, nada era registrado.
O bootstrap lê CLAUDE_PROJECT_DIR dentro do Python (funciona em bash, PowerShell e cmd) e chama este launcher.

Política de falha:
- FECHADA para os hooks que decidem se uma ferramenta pode rodar (PreToolUse: pre-tool-check, agent-guard, skill-gate):
  qualquer exceção, arquivo ausente ou saída inesperada vira uma decisão JSON "deny" (exit 0) = a ferramenta é
  BLOQUEADA, com o motivo. (Não usamos exit 2: o PowerShell o converte em 1, que o Claude Code trata como não bloqueante.)
- VISÍVEL para os demais (SessionStart, UserPromptSubmit, PostToolUse, Stop): não travam a sessão (um Stop com exit 2
  prenderia o Claude), mas o erro vai para audit/history/hook-errors.log e para o stderr.
  No UserPromptSubmit isso é o lado seguro: se o hook falhar, nenhuma aprovação é aplicada.
"""
from __future__ import annotations

import json
import os
import runpy
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
FAIL_CLOSED = {"pre-tool-check.py", "agent-guard.py", "skill-gate.py"}
ALLOWED = FAIL_CLOSED | {"skill-integrity.py", "user-prompt-submit.py", "audit-log.py", "stop-validation.py"}


def _log_error(name: str, msg: str) -> None:
    try:
        root = Path(os.environ.get("ARES_ROOT") or HERE.parents[1])
        log = root / "audit" / "history" / "hook-errors.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {name}: {msg}\n")
    except Exception:
        pass


def _fail(name: str, msg: str, closed: bool) -> None:
    """Falha fechada = DECISÃO JSON 'deny' + exit 0 (não exit 2).

    Motivo: no `powershell -Command`, o exit 2 de um programa nativo vira 1 ("não bloqueante") e a ação passaria.
    A decisão JSON no stdout com exit 0 é honrada igual em bash, cmd e PowerShell.
    """
    _log_error(name, msg)
    try:
        sys.stderr.write(f"[ARES] hook {name} falhou: {msg}\n")
        sys.stderr.flush()
    except Exception:
        pass
    if closed:
        reason = (f"[ARES] hook {name} falhou ({msg[:200]}). Ação BLOQUEADA por segurança (falha fechada). "
                  "Veja audit/history/hook-errors.log; manutenção com ARES_MAINTENANCE=1.")
        try:
            sys.stdout.write(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                                                "permissionDecision": "deny",
                                                                "permissionDecisionReason": reason}},
                                        ensure_ascii=True))
            sys.stdout.flush()
        except Exception:
            sys.exit(2)  # sem stdout utilizável: último recurso
    sys.exit(0)


def main() -> None:
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    if len(sys.argv) < 2:
        _fail("_launcher", "nenhum hook informado", closed=True)
    name, args = sys.argv[1], sys.argv[2:]
    closed = name in FAIL_CLOSED
    target = HERE / name
    if name not in ALLOWED or not target.is_file():
        _fail(name, f"hook desconhecido ou ausente: {target}", closed=True)
    sys.path.insert(0, str(HERE))
    sys.argv = [str(target), *args]
    try:
        runpy.run_path(str(target), run_name="__main__")
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        if code in (0, 2):
            raise
        _fail(name, f"saiu com código {code}: {e.code!r}", closed)
    except BaseException as e:  # noqa: BLE001 — qualquer falha precisa de política explícita
        _fail(name, f"{type(e).__name__}: {e} | {traceback.format_exc(limit=3).strip()[-600:]}", closed)


if __name__ == "__main__":
    main()
