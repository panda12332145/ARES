"""PostToolUse / SubagentStop: trilha de auditoria em audit/history/YYYY-MM-DD.jsonl (com redação de segredos)."""
from __future__ import annotations

import json
import re
from datetime import date

from _hooklib import core, read_input

REDACT = re.compile(r"(?i)(password|passwd|secret|token|api[_-]?key|authorization|bearer)(\s*[=:]\s*|\s+)(\S+)")


def clip(s: object, n: int = 300) -> str:
    s = REDACT.sub(lambda m: f"{m.group(1)}{m.group(2)}***", str(s))
    return s if len(s) <= n else s[:n] + "…"


def main() -> None:
    d = read_input()
    ti = d.get("tool_input") or {}
    st = core.load_state()
    entry = {
        "ts": core.now(),
        "event": d.get("hook_event_name"),
        "session": d.get("session_id"),
        "agent": d.get("agent_type") or d.get("agent_id"),
        "run": st["run_id"] if st else None,
        "stage": st["stage"] if st else None,
        "tool": d.get("tool_name"),
        "target": clip(ti.get("file_path") or ti.get("path") or ti.get("command") or ti.get("pattern") or ti.get("skill") or ""),
    }
    out = core.AUDIT / "history" / f"{date.today().isoformat()}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    try:
        main()
    except Exception:  # audit logging must never break the session
        pass
