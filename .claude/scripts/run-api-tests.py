#!/usr/bin/env python
"""Testes de API/contrato do ARES.

- Python: roda pytest só nos testes de API (pasta tests/api ou marcador 'api'), via run-tests.py.
- Node/Playwright: roda 'npx playwright test' (APIRequestContext) se houver playwright.config.*.
Uso: python .claude/scripts/run-api-tests.py --target workspace/projetos/meu-app [--paths tests/api] [--base-url http://127.0.0.1:8000]
O --base-url precisa estar em manifests/targets.yaml.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402

HERE = Path(__file__).resolve().parent


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", required=True)
    ap.add_argument("--paths", nargs="*", default=[])
    ap.add_argument("--base-url", default="")
    a = ap.parse_args()
    target = R.resolve_target(a.target)
    env = {}
    if a.base_url:
        host = (urlparse(a.base_url).hostname or "").lower()
        if host not in R.allowed_hosts():
            sys.exit(f"ERRO: {a.base_url} não está em manifests/targets.yaml (alvos autorizados: {sorted(R.allowed_hosts())})")
        env = {"API_BASE_URL": a.base_url, "BASE_URL": a.base_url}

    if list(target.glob("playwright.config.*")):
        npx = shutil.which("npx") or shutil.which("npx.cmd")
        ev = R.evidence_dir("api-tests", target.name)
        res = R.run([npx, "playwright", "test", "--reporter=junit"], ev / "output.log", cwd=target,
                    env={**env, "PLAYWRIGHT_JUNIT_OUTPUT_NAME": str(ev / "junit.xml")}, timeout=7200)
        R.write_json(ev / "summary.json", {"runner": "playwright", "status": "passed" if res["returncode"] == 0 else "failed", **res})
        print(f"[ARES] playwright rc={res['returncode']} evidência={R.rel(ev)}")
        return 0 if res["returncode"] == 0 else 1

    paths = a.paths or (["tests/api"] if (target / "tests" / "api").exists() else [])
    cmd = [sys.executable, str(HERE / "run-tests.py"), "--target", str(target), "--kind", "api-tests"]
    if paths:
        cmd += ["--paths", *paths]
    else:
        cmd += ["-m", "api"]
    import os
    return subprocess.call(cmd, env={**os.environ, **env})


if __name__ == "__main__":
    sys.exit(main())
