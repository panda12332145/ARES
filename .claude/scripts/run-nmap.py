#!/usr/bin/env python
"""Nmap do ARES — varredura de rede SÓ contra hosts de manifests/targets.yaml (padrão localhost).

Uso:
  python .claude/scripts/run-nmap.py --target 127.0.0.1 [--ports 1-1024] [--profile default|quick|service|vuln] [--active]
  padrão = descoberta de portas + versão de serviço (-sV). SEM scripts intrusivos.
  --profile vuln  = NSE 'vuln' (intrusivo) -> exige --active E aprovação do usuário.
  --active        = libera varredura mais agressiva/scripts (ainda só contra o alvo autorizado).

Motor: nmap de manifests/tools-registry.yaml (nmap.path) ou do PATH. Sem nmap, grava status 'not_run' com o motivo.
Evidência: audit/evidence/nmap/<timestamp>-<host>/{nmap.log, nmap.xml, nmap.nmap, summary.json}
Nunca escaneia host fora da allowlist; nunca simula resultado.
"""
from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402

PROFILES = {
    "quick": ["-T4", "-F"],                                    # top 100 portas
    "default": ["-T4", "-sV", "--version-light"],              # portas comuns + versão
    "service": ["-T4", "-sV", "-sC", "--version-all"],         # versão + scripts default (safe)
    "vuln": ["-T4", "-sV", "--script", "vuln"],               # NSE vuln (intrusivo) -> só com --active
}


def host_of(target: str) -> str:
    t = target.strip()
    if "://" in t:
        return (urlparse(t).hostname or "").lower()
    return (urlparse(f"//{t}").hostname or t).lower()


def summarize(xml: Path) -> dict:
    ports = []
    try:
        root = ET.fromstring(xml.read_text(encoding="utf-8", errors="replace"))
    except (ET.ParseError, OSError):
        return {"ports": ports}
    for host in root.findall("host"):
        for p in host.findall("./ports/port"):
            st = p.find("state")
            if st is None or st.get("state") != "open":
                continue
            svc = p.find("service")
            ports.append({
                "port": int(p.get("portid", 0)),
                "proto": p.get("protocol"),
                "service": (svc.get("name") if svc is not None else None),
                "product": (svc.get("product") if svc is not None else None),
                "version": (svc.get("version") if svc is not None else None),
            })
    ports.sort(key=lambda x: x["port"])
    return {"open_ports": len(ports), "ports": ports}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", required=True)
    ap.add_argument("--ports", default="")
    ap.add_argument("--profile", choices=list(PROFILES), default="default")
    ap.add_argument("--active", action="store_true")
    a = ap.parse_args()

    host = host_of(a.target)
    allowed = R.allowed_hosts()
    if host not in allowed:
        sys.exit(f"ERRO: {a.target} (host '{host}') não autorizado. Inclua o host em manifests/targets.yaml "
                 f"(só o usuário) antes de escanear. Autorizados: {', '.join(sorted(allowed)) or 'nenhum'}")
    if a.profile == "vuln" and not a.active:
        sys.exit("ERRO: --profile vuln é intrusivo; exige --active e aprovação explícita do usuário.")
    if a.ports and not re.fullmatch(r"[0-9,\-]+", a.ports):
        sys.exit("ERRO: --ports aceita só números, vírgula e hífen (ex.: 1-1024,3306).")

    ev = R.evidence_dir("nmap", host)
    nmap = R.tool("nmap")
    if not nmap:
        R.write_json(ev / "summary.json", {"status": "not_run", "target": a.target, "profile": a.profile,
                     "reason": "nmap indisponível: rode install-tools.ps1 ou instale o Nmap e registre em tools-registry.yaml"})
        print(f"[ARES] nmap NÃO executado (ausente). Registrado em {R.rel(ev)}/summary.json")
        return 2

    args = list(PROFILES[a.profile])
    if a.active and a.profile != "vuln":
        args += ["-A"]
    if a.ports:
        args += ["-p", a.ports]
    base = ev / "nmap"
    cmd = [nmap, *args, "-oX", str(base.with_suffix(".xml")), "-oN", str(base.with_suffix(".nmap")), host]
    res = R.run(cmd, ev / "nmap.log", timeout=1800)
    xml = base.with_suffix(".xml")
    ok = xml.exists() and res["returncode"] == 0
    summary = {"status": "ok" if ok else "error", "engine": f"nmap ({nmap})", "target": a.target, "host": host,
               "profile": a.profile, "active": a.active, "evidence_dir": R.rel(ev), **res,
               **(summarize(xml) if xml.exists() else {})}
    R.write_json(ev / "summary.json", summary)
    print(f"[ARES] nmap {summary['status']} perfil={a.profile} alvo={host} evidência={R.rel(ev)}")
    if ok:
        print(f"[ARES] portas abertas: {summary.get('open_ports', 0)}")
        for p in summary.get("ports", [])[:30]:
            print(f"  - {p['port']}/{p['proto']} {p.get('service') or '?'} {p.get('product') or ''} {p.get('version') or ''}".rstrip())
    else:
        print(f"[ARES] nmap falhou (rc={res['returncode']}). Veja {res['log']}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
