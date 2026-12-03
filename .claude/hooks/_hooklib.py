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
    # ensure_ascii=True: o stdout dos hooks no Windows pode ser cp1252; um caminho com '✓' derrubava o hook
    # (UnicodeEncodeError -> saída 1 -> falha ABERTA). JSON só-ASCII é lido igual pelo Claude Code.
    sys.stdout.write(json.dumps(obj, ensure_ascii=True))
    sys.stdout.flush()


def pre_tool(decision: str, reason: str) -> None:
    emit({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": decision,
                                 "permissionDecisionReason": reason}})


def context(event: str, text: str) -> None:
    emit({"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}})


_LOCAL_UNC = re.compile(r"^[\\/]{2}(?:localhost|127\.0\.0\.1|\.|\?)[\\/]([a-zA-Z])\$[\\/]?(.*)$", re.IGNORECASE)


def norm(p: str | Path, cwd: str | None = None) -> Path:
    s = str(p).strip().strip('"').strip("'")
    if s.startswith("~"):
        s = os.path.expanduser(s)
    if os.name == "nt":
        # \\?\C:\... e \\?\UNC\... (prefixo de caminho longo) -> forma normal
        if s[:4] in ("\\\\?\\", "//?/"):
            s = s[4:]
            if s[:4].upper() == "UNC\\":
                s = "\\\\" + s[4:]
        # \\localhost\C$\x, \\127.0.0.1\C$\x, \\.\C$\x -> C:\x (antes viravam "fora do ARES" e só pediam confirmação)
        if m := _LOCAL_UNC.match(s):
            s = f"{m.group(1).upper()}:\\{m.group(2)}"
        if m := re.match(r"^/([a-zA-Z])(/|$)", s):  # Git Bash style /c/Users -> C:/Users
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


SECRET_GLOB = re.compile(r"(\.env\b(?!\.example|\.sample|\.template)|\.pem\b|\.key\b|\.pfx\b|\.p12\b|id_(rsa|ed25519|ecdsa)|"
                         r"credentials|\.npmrc|\.pypirc|\.netrc|secrets?\.(json|ya?ml|toml))", re.IGNORECASE)


def is_secret_glob(pattern: str) -> bool:
    """Grep(glob=".env") / Glob("**/*.pem") também leem segredos — antes só o nome do path era testado."""
    return bool(pattern) and bool(SECRET_GLOB.search(pattern))


WORKSPACE_SLUG = re.compile(r"workspace[\\/]+projetos[\\/]+([A-Za-z0-9][A-Za-z0-9._-]*)", re.IGNORECASE)


def workspace_slug(p: Path) -> str | None:
    """workspace/projetos/<slug>/... -> slug (o projeto dono do arquivo)."""
    if not is_under(p, core.WORKSPACE) or os.path.normcase(str(p)) == os.path.normcase(str(core.WORKSPACE)):
        return None
    rel = os.path.relpath(p, core.WORKSPACE).replace("\\", "/")
    return rel.split("/", 1)[0] or None


def session_id(data: dict) -> str | None:
    sid = data.get("session_id")
    return str(sid) if sid else None


def maintenance() -> bool:
    return os.environ.get("ARES_MAINTENANCE") == "1"


OFFENSIVE_DIR = "/.claude/skills-library/cybersecurity/offensive/"


def is_offensive_skill_path(p: Path) -> bool:
    """Uma skill ofensiva é 'usada' quando seu SKILL.md é lido para injetar num subagente."""
    return OFFENSIVE_DIR in ("/" + str(p).replace("\\", "/").lstrip("/"))


def offensive_allowed(state: dict | None) -> bool:
    """Só liberadas num run de auditoria cyber/completa ativo e não pausado (core.OFFENSIVE_MODES)."""
    if maintenance():
        return True
    return bool(state) and state.get("mode") in core.OFFENSIVE_MODES and not state.get("paused") \
        and state.get("stage") not in core.TERMINAL
