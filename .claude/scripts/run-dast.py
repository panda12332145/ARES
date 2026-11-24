#!/usr/bin/env python
"""DAST do ARES com OWASP ZAP — somente contra alvos listados em manifests/targets.yaml.

Uso:
  python .claude/scripts/run-dast.py --url http://127.0.0.1:8000 [--openapi http://127.0.0.1:8000/openapi.json]
         [--active] [--spider-minutes 2] [--active-minutes 10]
  padrão = baseline PASSIVO (spider + passive scan; não envia ataques).
  --active = scan ATIVO (envia payloads de ataque e pode alterar dados) — só com aprovação explícita do usuário.

Motor: ZAP local (manifests/tools-registry.yaml: zap.path + zap.java 17+) via Automation Framework (-autorun),
em modo -silent (sem checagem de atualização nem chamadas a serviços externos). Alternativa: Docker.
Sem motor disponível, grava status 'not_run' com o motivo — nunca simula resultado.
Evidência: audit/evidence/dast/<timestamp>-<host>/{plan.yaml, zap.json, zap.html, zap.log, summary.json}
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402

RISK = {"0": "informational", "1": "low", "2": "medium", "3": "high"}


def build_plan(url: str, openapi: str, active: bool, spider_min: int, active_min: int, ev: Path) -> dict:
    jobs: list[dict] = []
    if openapi:
        jobs.append({"type": "openapi", "parameters": {"apiUrl": openapi, "targetUrl": url, "context": "ares"}})
    jobs.append({"type": "spider", "parameters": {"context": "ares", "maxDuration": spider_min}})
    jobs.append({"type": "passiveScan-wait", "parameters": {"maxDuration": 5}})
    if active:
        jobs.append({"type": "activeScan", "parameters": {"context": "ares", "maxScanDurationInMins": active_min}})
    for template, name in (("traditional-json", "zap"), ("traditional-html", "zap")):
        jobs.append({"type": "report", "parameters": {"template": template, "reportDir": str(ev), "reportFile": name}})
    return {
        "env": {
            "contexts": [{"name": "ares", "urls": [url], "includePaths": [url.rstrip("/") + ".*"]}],
            "parameters": {"failOnError": True, "failOnWarning": False, "progressToStdout": True},
        },
        "jobs": jobs,
    }


def summarize(report: Path) -> dict:
    data = json.loads(report.read_text(encoding="utf-8"))
    by_risk: dict[str, int] = {}
    alerts = []
    for site in data.get("site", []):
        for a in site.get("alerts", []):
            risk = RISK.get(str(a.get("riskcode")), str(a.get("riskcode")))
            by_risk[risk] = by_risk.get(risk, 0) + 1
            inst = a.get("instances") or [{}]
            alerts.append({"risk": risk, "confidence": a.get("confidence"), "name": a.get("name"),
                           "cwe": f"CWE-{a['cweid']}" if str(a.get("cweid", "")) not in ("", "-1", "0") else None,
                           "count": int(a.get("count", len(inst)) or 0), "example": inst[0].get("uri")})
    order = {"high": 0, "medium": 1, "low": 2, "informational": 3}
    alerts.sort(key=lambda x: order.get(x["risk"], 9))
    return {"alerts_total": len(alerts), "by_risk": by_risk, "alerts": alerts}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--openapi", default="")
    ap.add_argument("--active", action="store_true")
    ap.add_argument("--spider-minutes", type=int, default=2)
    ap.add_argument("--active-minutes", type=int, default=10)
    a = ap.parse_args()

    allowed = R.allowed_hosts()
    for u in filter(None, [a.url, a.openapi]):
        h = (urlparse(u).hostname or "").lower()
        if h not in allowed:
            sys.exit(f"ERRO: {u} não autorizado. Inclua o host em manifests/targets.yaml (usuário) antes de testar.")

    ev = R.evidence_dir("dast", urlparse(a.url).hostname or "target")
    reg = R.registry()
    jar, java = reg.get("zap.path", ""), reg.get("zap.java", "")
    mode = "active" if a.active else "baseline"

    if jar and java and Path(jar).exists() and Path(java).exists():
        plan = ev / "plan.yaml"
        plan.write_text(json.dumps(build_plan(a.url, a.openapi, a.active, a.spider_minutes, a.active_minutes, ev), indent=2),
                        encoding="utf-8")  # JSON is valid YAML
        home = Path(reg.get("zap.home") or Path(jar).parent.parent / "zap-home")
        home.mkdir(parents=True, exist_ok=True)
        xmx = max(1024, R.total_ram_mb() // 4)
        cmd = [java, f"-Xmx{xmx}m", "-jar", jar, "-cmd", "-silent", "-dir", str(home), "-autorun", str(plan)]
        timeout = 60 * (a.spider_minutes + (a.active_minutes if a.active else 0) + 15)
        res = R.run(cmd, ev / "zap.log", cwd=Path(jar).parent, timeout=timeout)
        engine = f"zap-local {reg.get('zap.version', '')}".strip()
    elif shutil.which("docker"):
        script = "zap-full-scan.py" if a.active else ("zap-api-scan.py" if a.openapi else "zap-baseline.py")
        target = (a.openapi or a.url).replace("127.0.0.1", "host.docker.internal").replace("localhost", "host.docker.internal")
        cmd = [shutil.which("docker"), "run", "--rm", "-v", f"{ev}:/zap/wrk:rw", "ghcr.io/zaproxy/zaproxy:stable", script,
               "-t", target, "-J", "zap.json", "-r", "zap.html", "-I"] + (["-f", "openapi"] if a.openapi else [])
        res = R.run(cmd, ev / "zap.log", timeout=7200)
        engine = "docker"
    else:
        R.write_json(ev / "summary.json", {"status": "not_run", "url": a.url, "mode": mode,
                                           "reason": "ZAP indisponível: rode install-tools.ps1 (requer Java 17+) ou instale Docker"})
        print(f"[ARES] DAST NÃO executado (sem ZAP/Docker). Registrado em {R.rel(ev)}/summary.json")
        return 2

    report = ev / "zap.json"
    ok = report.exists() and res["returncode"] in (0, 1, 2)
    summary = {"status": "ok" if ok else "error", "engine": engine, "mode": mode, "url": a.url, "openapi": a.openapi or None,
               "evidence_dir": R.rel(ev), **res, **(summarize(report) if report.exists() else {})}
    R.write_json(ev / "summary.json", summary)
    print(f"[ARES] DAST {summary['status']} ({engine}, {mode}) alvo={a.url} evidência={R.rel(ev)}")
    if ok:
        print(f"[ARES] alertas: {summary['alerts_total']} por risco: {summary['by_risk']}")
        for al in summary["alerts"][:25]:
            print(f"  - [{al['risk']}] {al['name']} ({al['cwe'] or '-'}) x{al['count']} ex: {al['example']}")
    else:
        print(f"[ARES] ZAP falhou (rc={res['returncode']}). Veja {res['log']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
