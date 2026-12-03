"""Helpers for the ARES run-*.py scripts: tool registry, evidence dirs, parallelism, process execution."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ares_core as core  # noqa: E402

for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except Exception:
        pass

ROOT = core.ROOT
REGISTRY = ROOT / "manifests" / "tools-registry.yaml"
SKILLS = Path(__file__).resolve().parents[1] / "skills"  # code location, independent of ARES_ROOT (data)
CPU = os.cpu_count() or 4


def registry() -> dict[str, str]:
    """Flatten tools-registry.yaml into {'semgrep.path': ..., 'python': ...}."""
    out: dict[str, str] = {}
    if not REGISTRY.exists():
        return out
    section = None
    for line in REGISTRY.read_text(encoding="utf-8").splitlines():
        if m := re.match(r"^(\w+):\s*'(.*)'\s*$", line):
            out[m.group(1)] = m.group(2)
            section = None
        elif m := re.match(r"^(\w+):\s*$", line):
            section = m.group(1)
        elif section and (m := re.match(r"^\s+(\w+):\s*'(.*)'\s*$", line)):
            out[f"{section}.{m.group(1)}"] = m.group(2)
    return out


def tool(name: str) -> str | None:
    """Path of a registered tool, or the one on PATH."""
    p = registry().get(f"{name}.path")
    if p and Path(p).exists():
        return p
    return shutil.which(name.replace("_", "-"))


def venv_python() -> str:
    p = registry().get("python")
    return p if p and Path(p).exists() else sys.executable


def ensure_venv(modules: list[str]) -> None:
    """Re-exec the current script with the tools venv if a module is missing."""
    try:
        for m in modules:
            __import__(m)
    except ImportError:
        vp = venv_python()
        if Path(vp).resolve() != Path(sys.executable).resolve() and not os.environ.get("ARES_REEXEC"):
            os.environ["ARES_REEXEC"] = "1"
            sys.exit(subprocess.call([vp, *sys.argv]))


def stamp() -> str:
    return datetime.now().strftime("%Y%m%d-%H%M%S")


_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe(s: str) -> str:
    """Nomes de evidência sem separador de caminho nem '..' (evita gravar fora de audit/evidence)."""
    return _SAFE.sub("-", s).strip(".-")[:80]


def evidence_dir(kind: str, label: str = "") -> Path:
    kind_s, label_s = _safe(kind), _safe(label)
    if not kind_s:
        sys.exit(f"ERRO: tipo de evidência inválido: {kind!r}")
    base = core.AUDIT / "evidence" / kind_s
    d = base / (stamp() + (f"-{label_s}" if label_s else ""))
    n = 1
    while d.exists():  # execuções paralelas no mesmo segundo
        n += 1
        d = base / (stamp() + (f"-{label_s}" if label_s else "") + f"-{n}")
    d.mkdir(parents=True, exist_ok=False)
    return d


def work_dir(*parts: str) -> Path:
    """Large scratch data (CodeQL DBs) outside OneDrive."""
    d = Path(registry().get("tools_root", str(Path.home() / ".ares" / "tools"))).parent / "work"
    d = d.joinpath(*parts)
    d.mkdir(parents=True, exist_ok=True)
    return d


def resolve_file(t: str) -> Path:
    """Arquivo só de LEITURA (ex.: REVIEW-NNN.json para validação). Sem restrição de pasta: nada é executado."""
    p = Path(t)
    if not p.is_absolute():
        p = ROOT / p
    p = p.resolve()
    if not p.is_file():
        sys.exit(f"ERRO: arquivo não encontrado: {p}")
    return p


def resolve_target(t: str) -> Path:
    """Alvo dos scanners/testes: SEMPRE dentro de workspace/projetos/ (os testes executam código do alvo).

    Antes aceitava qualquer pasta — ex.: um conftest.py gravado em audit/findings virava execução arbitrária.
    """
    p = Path(t)
    if not p.is_absolute():
        p = ROOT / p
    p = p.resolve()
    if not core.is_within(p, core.WORKSPACE):
        sys.exit(f"ERRO: alvo fora de workspace/projetos/ recusado: {p}")
    if p == core.WORKSPACE.resolve():
        sys.exit("ERRO: indique o projeto (workspace/projetos/<slug>), não a pasta inteira.")
    if not p.exists():
        sys.exit(f"ERRO: alvo não encontrado: {p}")
    return p


def run(cmd: list[str], log: Path, cwd: Path | None = None, env: dict | None = None, timeout: int | None = None) -> dict:
    """Run a command, tee output to a log file, return a result record (never raises)."""
    t0 = time.time()
    e = {**os.environ, "PYTHONUTF8": "1", **(env or {})}
    try:
        with log.open("w", encoding="utf-8", errors="replace") as fh:
            fh.write("$ " + " ".join(f'"{c}"' if " " in c else c for c in cmd) + "\n\n")
            fh.flush()
            proc = subprocess.run(cmd, cwd=cwd, env=e, stdout=fh, stderr=subprocess.STDOUT, timeout=timeout)
        rc = proc.returncode
        err = None
    except FileNotFoundError as ex:
        rc, err = 127, f"executável não encontrado: {ex}"
    except subprocess.TimeoutExpired:
        rc, err = 124, f"timeout após {timeout}s"
    return {"cmd": cmd, "returncode": rc, "seconds": round(time.time() - t0, 1), "log": rel(log), "error": err}


def rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def total_ram_mb() -> int:
    try:
        import ctypes

        class MEMSTAT(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        s = MEMSTAT()
        s.dwLength = ctypes.sizeof(MEMSTAT)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(s))  # type: ignore[attr-defined]
        return int(s.ullTotalPhys / 1024 / 1024)
    except Exception:
        return 8192


def allowed_hosts() -> set[str]:
    from urllib.parse import urlparse
    path = ROOT / "manifests" / "targets.yaml"
    hosts = set()
    if path.exists():
        for item in core.read_simple_yaml_list(path, "allowed_targets"):
            u = urlparse(item if "://" in item else f"http://{item}")
            if u.hostname:
                hosts.add(u.hostname.lower())
    return hosts


SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", "dist", "build", ".mypy_cache", ".tox"}
LANG_EXT = {
    "python": {".py"},
    "javascript": {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"},
    "java": {".java", ".kt"},
    "csharp": {".cs"},
    "go": {".go"},
    "ruby": {".rb"},
    "cpp": {".c", ".cc", ".cpp", ".h", ".hpp"},
}


def detect_languages(target: Path) -> list[str]:
    found: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(target):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            ext = os.path.splitext(f)[1].lower()
            for lang, exts in LANG_EXT.items():
                if ext in exts:
                    found.add(lang)
    return sorted(found)
