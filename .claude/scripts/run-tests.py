#!/usr/bin/env python
"""Testes do ARES com evidência real (pytest paralelo com xdist; npm test para projetos Node).

Uso:
  python .claude/scripts/run-tests.py --target workspace/projetos/meu-app [--paths tests/unit] [-m "not slow"] [--kind pytest]
Evidência: audit/evidence/<kind>/<timestamp>/{junit.xml, coverage.xml, output.log, summary.json}
Interpretador: <projeto>/.venv se existir; senão o venv de ferramentas do ARES.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402


def project_python(target: Path) -> str:
    for cand in (target / ".venv" / "Scripts" / "python.exe", target / "venv" / "Scripts" / "python.exe",
                 target / ".venv" / "bin" / "python"):
        if cand.exists():
            return str(cand)
    return R.venv_python()


def has_module(py: str, mod: str) -> bool:
    return subprocess.run([py, "-c", f"import {mod}"], capture_output=True).returncode == 0


def junit_counts(path: Path) -> dict:
    if not path.exists():
        return {}
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    c = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0}
    for s in suites:
        for k in c:
            c[k] += int(s.get(k, 0) or 0)
    c["passed"] = c["tests"] - c["failures"] - c["errors"] - c["skipped"]
    return c


def run_pytest(target: Path, ev: Path, paths: list[str], marker: str, cov: bool) -> dict:
    py = project_python(target)
    cmd = [py, "-m", "pytest", f"--junitxml={ev / 'junit.xml'}", "-q", "-rA"]
    if has_module(py, "xdist"):
        cmd += ["-n", "auto"]
    if cov and has_module(py, "pytest_cov"):
        cmd += ["--cov=.", f"--cov-report=xml:{ev / 'coverage.xml'}", "--cov-report=term"]
    if marker:
        cmd += ["-m", marker]
    cmd += paths
    res = R.run(cmd, ev / "output.log", cwd=target, timeout=7200)
    counts = junit_counts(ev / "junit.xml")
    if res["returncode"] == 5:
        status = "no_tests"
    elif res["returncode"] == 0 and counts.get("tests", 0) > 0:
        status = "passed"
    else:
        status = "failed"
    return {"runner": "pytest", "python": py, "status": status, "counts": counts, **res}


def run_npm(target: Path, ev: Path) -> dict:
    import shutil
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    if not npm:
        return {"runner": "npm", "status": "not_run", "reason": "npm não encontrado"}
    res = R.run([npm, "test", "--silent"], ev / "output.log", cwd=target, env={"CI": "1"}, timeout=7200)
    return {"runner": "npm", "status": "passed" if res["returncode"] == 0 else "failed", **res}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", required=True)
    ap.add_argument("--paths", nargs="*", default=[])
    ap.add_argument("-m", "--marker", default="")
    ap.add_argument("--kind", default="pytest", help="subpasta de evidência (pytest | api-tests)")
    ap.add_argument("--no-cov", action="store_true")
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    target = R.resolve_target(a.target)
    ev = R.evidence_dir(a.kind, a.label or target.name)

    is_node = (target / "package.json").exists() and not any(target.glob("**/*.py"))
    result = run_npm(target, ev) if is_node else run_pytest(target, ev, a.paths, a.marker, not a.no_cov)
    summary = {"target": R.rel(target), "evidence_dir": R.rel(ev), **result}
    R.write_json(ev / "summary.json", summary)
    print(json.dumps({k: summary[k] for k in ("status", "evidence_dir") if k in summary} | {"counts": summary.get("counts")}, ensure_ascii=False))
    print(f"[ARES] registre com: python .claude/scripts/ares.py record-tests --result "
          f"{'passed' if result['status'] == 'passed' else 'failed'} --evidence {summary['evidence_dir']}")
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    sys.exit(main())
