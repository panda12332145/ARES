"""PostToolUse / SubagentStop: trilha de auditoria em audit/history/YYYY-MM-DD.jsonl (data UTC), com redação de segredos.

Erros não são mais engolidos em silêncio: o _launcher.py grava qualquer falha em audit/history/hook-errors.log.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone

from _hooklib import core, read_input

# ordem importa: formatos específicos primeiro, depois chave=valor genérico
_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    # credenciais embutidas em URL: scheme://user:SENHA@host
    (re.compile(r"(\b[a-z][a-z0-9+.-]*://[^:/\s@]+:)([^@\s]+)(@)", re.I), r"\1***\3"),
    # Authorization: Bearer/Basic/Token xxx  (e "Bearer xxx" solto)
    (re.compile(r"(?i)\b(authorization\s*[:=]\s*)(?:(bearer|basic|token|digest)\s+)?[^\s\"',;]+"),
     lambda m: f"{m.group(1)}{(m.group(2) + ' ') if m.group(2) else ''}***"),
    (re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}"), r"\1 ***"),
    # tokens com prefixo conhecido (Anthropic, OpenAI, GitHub, Slack, AWS, Google, Asaas, JWT)
    (re.compile(r"\b(sk-ant-[\w-]{6,}|sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_\w{20,}|"
                r"xox[abprs]-[\w-]{10,}|AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|AIza[\w-]{30,}|\$?aact_[\w$]{8,}|"
                r"eyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{4,})"), "***"),
    # chave=valor / "chave": "valor" (password, secret, token, api_key, access_key, client_secret, private_key, pwd)
    (re.compile(r"(?i)([\"']?\b(?:password|passwd|pwd|secret|client[_-]?secret|token|access[_-]?token|refresh[_-]?token|"
                r"api[_-]?key|access[_-]?key|private[_-]?key|session[_-]?id)\b[\"']?\s*[:=]\s*[\"']?)([^\s\"',;&}]+)"),
     r"\1***"),
    # --password x / -p x em linha de comando
    (re.compile(r"(?i)(--?(?:password|passwd|token|api-key|secret)[ =])(\S+)"), r"\1***"),
]


def redact(s: str) -> str:
    for rx, repl in _PATTERNS:
        s = rx.sub(repl, s)
    return s


def clip(s: object, n: int = 300) -> str:
    s = redact(str(s))
    return s if len(s) <= n else s[:n] + "…"


def main() -> None:
    d = read_input()
    ti = d.get("tool_input") or {}
    st = core.session_state(d.get("session_id"))  # o run desta conversa
    target = (ti.get("file_path") or ti.get("notebook_path") or ti.get("path") or ti.get("command")
              or ti.get("pattern") or ti.get("skill") or ti.get("description") or ti.get("url") or "")
    entry = {
        "ts": core.now(),
        "event": d.get("hook_event_name"),
        "session": d.get("session_id"),
        "agent": d.get("agent_type") or d.get("agent_id"),
        "run": st["run_id"] if st else None,
        "project": st.get("slug") if st else None,
        "mode": st.get("mode") if st else None,
        "stage": st["stage"] if st else None,
        "tool": d.get("tool_name"),
        "subagent_type": ti.get("subagent_type"),
        "model": ti.get("model"),
        "target": clip(target),
    }
    entry = {k: v for k, v in entry.items() if v not in (None, "")}
    day = datetime.now(timezone.utc).date().isoformat()
    out = core.AUDIT / "history" / f"{day}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    main()
