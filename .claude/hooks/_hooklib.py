"""Shared helpers for ARES hooks (stdlib only)."""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ares_core as core  # noqa: E402

ROOT = core.ROOT


def read_input() -> dict:
    try:
        raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
        return json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return {}


def emit(obj: dict) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))
    sys.stdout.flush()


def pre_tool(decision: str, reason: str) -> None:
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                 "permissionDecisionReason": reason}})


def context(event: str, text: str) -> None:
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


def norm(p: str | Path, cwd: str | None = None) -> Path:
    s = str(p)
    if os.name == "nt" and (m := re.match(r"^/([a-zA-Z])(/|$)", s)):  # Git Bash style /c/Users -> C:/Users
        s = f"{m.group(1).upper()}:/{s[3:]}"
    p = Path(s)
    if not p.is_absolute():
        p = Path(cwd or os.getcwd()) / p
    try:
        return p.resolve()
    except OSError:
        return p


def is_under(child: Path, parent: Path) -> bool:
    c = os.path.normcase(str(child))
    pa = os.path.normcase(str(parent))
    return c == pa or c.startswith(pa.rstrip("\\/") + os.sep)


def rel_to_root(p: Path) -> str | None:
    if is_under(p, ROOT):
        return os.path.relpath(p, ROOT).replace("\\", "/")
    return None


SECRET_NAME = re.compile(
    r"^(\.env(\.(?!example$|sample$|template$)[\w.-]+)?|.*\.(pem|key|p12|pfx|jks|keystore)|id_(rsa|dsa|ecdsa|ed25519)(\.pub)?"
    r"|credentials(\.json)?|secrets?\.(json|ya?ml|toml)|\.npmrc|\.pypirc|\.netrc)$",
    re.IGNORECASE,
)
SECRET_IN_CMD = re.compile(
    r"(?<![\w-])\.env(?!\.example|\.sample|\.template)(\.[\w-]+)?(?![\w])|\bid_(rsa|ed25519|ecdsa)\b|\.pem\b|\.pfx\b|\.p12\b",
    re.IGNORECASE,
)
WRITE_OP = re.compile(
    r"(\s>{1,2}\s*\S|^\s*>|\bsed\s+-i|\btee\b|\bmv\b|\brm\b|\bcp\b|\btouch\b|\bmkdir\b|\bdd\b|\btruncate\b|"
    r"Set-Content|Add-Content|Out-File|Remove-Item|Move-Item|Copy-Item|New-Item|Rename-Item|"
    r"\bgit\s+(apply|checkout|reset|restore|clean|stash)\b|open\([^)]*['\"][wa]['\"]|write_text|write_bytes)",
    re.IGNORECASE,
)


def is_secret_path(p: Path) -> bool:
    return bool(SECRET_NAME.match(p.name))


def maintenance() -> bool:
    return os.environ.get("ARES_MAINTENANCE") == "1"
