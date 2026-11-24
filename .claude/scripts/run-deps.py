#!/usr/bin/env python
"""Auditoria de dependências do ARES: pip-audit + OSV-Scanner em paralelo.

Uso: python .claude/scripts/run-deps.py --target workspace/projetos/meu-app
Evidência: audit/evidence/deps/<timestamp>/{pip-audit-*.json, osv.json, summary.json, logs}
pip-audit roda com --no-deps --disable-pip (não instala nem executa código dos pacotes; exige versões fixadas).
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402


def pip_audit(req: Path, ev: Path) -> dict:
    exe = R.tool("pip_audit")
    if not exe:
        return {"tool": "pip-audit", "status": "not_run", "reason": "pip-audit não instalado"}
    out = ev / f"pip-audit-{req.stem}.json"
    res = R.run([exe, "-r", str(req), "--no-deps", "--disable-pip", "--format", "json", "--output", str(out), "--progress-spinner", "off"],
                ev / "logs" / f"pip-audit-{req.stem}.log", timeout=1800)
    vulns = None
    if out.exists():
        try:
            data = json.loads(out.read_text(encoding="utf-8"))
            deps = data.get("dependencies", data if isinstance(data, list) else [])
            vulns = sum(len(d.get("vulns", [])) for d in deps)
        except Exception:
            pass
    ok = res["returncode"] in (0, 1) and out.exists()
    return {"tool": "pip-audit", "file": R.rel(req), "status": "ok" if ok else "error", "vulnerabilities": vulns, **res}


def osv(target: Path, ev: Path) -> dict:
    exe = R.tool("osv_scanner")
    if not exe:
        return {"tool": "osv-scanner", "status": "not_run", "reason": "osv-scanner não instalado"}
    out = ev / "osv.json"
    res = R.run([exe, "scan", "source", "-r", str(target), "--format", "json", "--output", str(out)], ev / "logs" / "osv.log", timeout=1800)
    vulns = None
    if out.exists():
        try:
            data = json.loads(out.read_text(encoding="utf-8"))
            vulns = sum(len(p.get("vulnerabilities", [])) for r in data.get("results", []) for p in r.get("packages", []))
        except Exception:
            pass
    # exit 1 = vulnerabilities found, 128 = no lockfiles found
    status = "ok" if res["returncode"] in (0, 1) else ("no_manifests" if res["returncode"] == 128 else "error")
    return {"tool": "osv-scanner", "status": status, "vulnerabilities": vulns, **res}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--target", required=True)
    ap.add_argument("--label", default="")
    a = ap.parse_args()
    target = R.resolve_target(a.target)
    ev = R.evidence_dir("deps", a.label or target.name)
    (ev / "logs").mkdir()
    reqs = [p for p in target.rglob("requirements*.txt") if not set(p.parts) & R.SKIP_DIRS]
    with ThreadPoolExecutor(max_workers=1 + len(reqs)) as pool:
        futs = [pool.submit(osv, target, ev)] + [pool.submit(pip_audit, r, ev) for r in reqs]
        runs = [f.result() for f in futs]
    summary = {"target": R.rel(target), "evidence_dir": R.rel(ev), "runs": runs,
               "total_vulnerabilities": sum(r.get("vulnerabilities") or 0 for r in runs)}
    R.write_json(ev / "summary.json", summary)
    for r in runs:
        print(f"[ARES] {r['tool']:12s} {r.get('file', ''):40s} status={r['status']} vulns={r.get('vulnerabilities')}")
    print(f"[ARES] evidência: {summary['evidence_dir']}")
    return 0 if all(r["status"] in ("ok", "not_run", "no_manifests") for r in runs) else 1


if __name__ == "__main__":
    sys.exit(main())
