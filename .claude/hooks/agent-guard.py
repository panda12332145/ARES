"""Per-agent PreToolUse guard (configured in each agent's frontmatter `hooks:`).

Options:
  --allow-write PREFIX   (repeatable) Edit/Write only under these ARES-relative prefixes
  --bash-allow REGEX     (repeatable) Bash/PowerShell command must match one of them
  --no-bash              deny any shell command
  --check-targets        every http(s) URL in a shell command must be in manifests/targets.yaml
"""
from __future__ import annotations

import argparse
import re
from urllib.parse import urlparse

from _hooklib import ROOT, core, norm, pre_tool, read_input, rel_to_root

URL = re.compile(r"https?://[^\s'\"<>|]+", re.IGNORECASE)


def allowed_hosts() -> set[str]:
    path = ROOT / "manifests" / "targets.yaml"
    hosts = set()
    if path.exists():
        for item in core.read_simple_yaml_list(path, "allowed_targets"):
            u = urlparse(item if "://" in item else f"http://{item}")
            if u.hostname:
                hosts.add(f"{u.hostname.lower()}:{u.port}" if u.port else u.hostname.lower())
    return hosts


def host_ok(url: str, hosts: set[str]) -> bool:
    u = urlparse(url)
    if not u.hostname:
        return False
    h = u.hostname.lower()
    return h in hosts or (u.port is not None and f"{h}:{u.port}" in hosts)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--allow-write", action="append", default=[])
    ap.add_argument("--bash-allow", action="append", default=[])
    ap.add_argument("--no-bash", action="store_true")
    ap.add_argument("--check-targets", action="store_true")
    a = ap.parse_args()

    d = read_input()
    tool = d.get("tool_name", "")
    ti = d.get("tool_input") or {}
    cwd = d.get("cwd") or str(ROOT)

    if tool in {"Edit", "Write", "MultiEdit", "NotebookEdit"}:
        rel = rel_to_root(norm(ti.get("file_path") or ti.get("notebook_path") or "", cwd))
        prefixes = [p.strip("/").replace("\\", "/") for p in a.allow_write]
        if rel is None or not any(rel == p or rel.startswith(p + "/") for p in prefixes):
            pre_tool("deny", f"Este agente só pode escrever em: {', '.join(prefixes) or '(nada)'}. Ele relata; quem corrige é outro agente.")
        return

    if tool in {"Bash", "PowerShell"}:
        cmd = ti.get("command", "")
        if a.no_bash:
            pre_tool("deny", "Este agente não executa comandos de shell.")
            return
        if a.bash_allow and re.search(r"[;&|`\n]|\$\(|>\s*\S", cmd):
            pre_tool("deny", "Encadeamento/redirecionamento de comandos não é permitido para este agente. Rode um script por vez.")
            return
        if a.bash_allow and not any(re.search(rx, cmd, re.IGNORECASE) for rx in a.bash_allow):
            pre_tool("deny", "Comando fora da lista permitida deste agente. Use os scripts .claude/scripts/run-*.py.")
            return
        if a.check_targets:
            hosts = allowed_hosts()
            bad = [u for u in URL.findall(cmd) if not host_ok(u, hosts)]
            if bad:
                pre_tool("deny", f"Alvo não autorizado: {bad[0]}. Testes ativos só contra manifests/targets.yaml "
                                 f"({', '.join(sorted(hosts)) or 'vazio'}).")


if __name__ == "__main__":
    main()
