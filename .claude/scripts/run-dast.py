#!/usr/bin/env python
"""DAST do ARES com OWASP ZAP — somente contra alvos listados em manifests/targets.yaml.

Uso: python .claude/scripts/run-dast.py --url http://127.0.0.1:8000 [--active] [--openapi http://127.0.0.1:8000/openapi.json]
  padrão = baseline (passivo). --active = scan ativo (altera estado; exige aprovação do usuário antes).
Motores, nesta ordem: Docker (ghcr.io/zaproxy/zaproxy:stable) ou ZAP local (variável ZAP_PATH -> zap.bat, requer Java 17+).
Sem motor disponível, grava status 'not_run' com o motivo — nunca simula resultado.
"""
from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--openapi", default="")
    ap.add_argument("--active", action="store_true")
    a = ap.parse_args()

    allowed = R.allowed_hosts()
    for u in filter(None, [a.url, a.openapi]):
        h = (urlparse(u).hostname or "").lower()
        if h not in allowed:
            sys.exit(f"ERRO: {u} não autorizado. Inclua o host em manifests/targets.yaml (usuário) antes de testar.")

    ev = R.evidence_dir("dast", urlparse(a.url).hostname or "target")
    docker = shutil.which("docker")
    zap_path = os.environ.get("ZAP_PATH")
    if docker:
        script = "zap-full-scan.py" if a.active else ("zap-api-scan.py" if a.openapi else "zap-baseline.py")
        url = a.url.replace("127.0.0.1", "host.docker.internal").replace("localhost", "host.docker.internal")
        cmd = [docker, "run", "--rm", "-v", f"{ev}:/zap/wrk:rw", "ghcr.io/zaproxy/zaproxy:stable", script,
               "-t", (a.openapi.replace("127.0.0.1", "host.docker.internal") if a.openapi else url),
               "-J", "zap.json", "-r", "zap.html", "-I"]
        if a.openapi:
            cmd += ["-f", "openapi"]
        res = R.run(cmd, ev / "zap.log", timeout=7200)
        engine = "docker"
    elif zap_path and Path(zap_path).exists():
        cmd = [zap_path, "-cmd", "-quickurl", a.url, "-quickout", str(ev / "zap.json")]
        if not a.active:
            cmd += ["-quickprogress"]
        res = R.run(cmd, ev / "zap.log", timeout=7200)
        engine = "zap-local"
    else:
        R.write_json(ev / "summary.json", {"status": "not_run", "url": a.url,
                                           "reason": "ZAP indisponível: instale Docker Desktop ou ZAP + Java 17+ e defina ZAP_PATH"})
        print(f"[ARES] DAST NÃO executado (sem Docker/ZAP). Registrado em {R.rel(ev)}/summary.json")
        return 2
    status = "ok" if res["returncode"] in (0, 1, 2) and (ev / "zap.json").exists() else "error"
    R.write_json(ev / "summary.json", {"status": status, "engine": engine, "mode": "active" if a.active else "baseline", "url": a.url, **res})
    print(f"[ARES] DAST {status} ({engine}) evidência={R.rel(ev)}")
    return 0 if status == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
