#!/usr/bin/env python
"""Valida um REVIEW-NNN.json contra schemas/review.schema.json + regras do ARES.

Uso: python .claude/scripts/validate-findings.py audit/findings/REVIEW-001.json [--previous audit/findings/REVIEW-000.json]
Regras extras: etapa security_audit (metodologia Cloudflare security-audit) obrigatória e executada;
achados ARES-SEC confirmados e ativos exigem trust_boundary; IDs únicos; resumo bate com a contagem real; achados 'fixed' do review anterior que somem
precisam continuar listados (com status), para manter a rastreabilidade entre ciclos.
Exit 0 = válido, 1 = inválido.
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402

R.ensure_venv(["jsonschema"])
SCHEMA = Path(__file__).resolve().parent / "schemas" / "review.schema.json"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--previous", default="")
    a = ap.parse_args()
    p = R.resolve_target(a.path)
    errors: list[str] = []
    try:
        review = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        print(f"INVÁLIDO: JSON malformado: {e}")
        return 1
    try:
        import jsonschema
        v = jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
        for err in sorted(v.iter_errors(review), key=lambda e: list(e.path)):
            errors.append(f"schema: {'/'.join(map(str, err.path)) or '(raiz)'}: {err.message}")
    except ImportError:
        errors.append("aviso: jsonschema indisponível; só regras básicas foram checadas")

    sa = [c for c in review.get("checks", []) if c.get("name") == "security_audit"]
    if not sa:
        errors.append("etapa obrigatória ausente: checks[].name='security_audit' (skill security-audit da Cloudflare)")
    elif sa[0].get("status") != "executed" or not sa[0].get("evidence"):
        errors.append("etapa security_audit precisa de status 'executed' e evidence (análise de segurança sem a metodologia obrigatória)")

    findings = review.get("findings", [])
    for f in findings:
        if (str(f.get("id", "")).startswith("ARES-SEC-") and f.get("confidence") == "confirmed"
                and f.get("status") in ("open", "persists", "reappeared") and not f.get("trust_boundary")):
            errors.append(f"{f.get('id')}: achado confirmado sem trust_boundary (exigência da metodologia security-audit)")
    ids = [f.get("id") for f in findings]
    dup = [i for i, n in Counter(ids).items() if n > 1]
    if dup:
        errors.append(f"IDs duplicados: {dup}")
    active = Counter(str(f.get("severity")) for f in findings if f.get("status") not in ("fixed", "false_positive", "accepted"))
    for sev in ("critical", "high", "medium", "low", "informational"):
        if review.get("summary", {}).get(sev, 0) != active.get(sev, 0):
            errors.append(f"summary.{sev}={review.get('summary', {}).get(sev)} mas há {active.get(sev, 0)} achado(s) ativos")
    if a.previous:
        prev = json.loads(R.resolve_target(a.previous).read_text(encoding="utf-8"))
        missing = {f["id"] for f in prev.get("findings", [])} - set(ids)
        if missing:
            errors.append(f"achados do review anterior sumiram sem status (use fixed/persists/false_positive): {sorted(missing)}")

    hard = [e for e in errors if not e.startswith("aviso")]
    for e in errors:
        print(("AVISO: " if e.startswith("aviso") else "ERRO: ") + e)
    print("VÁLIDO" if not hard else f"INVÁLIDO ({len(hard)} erro(s))")
    return 0 if not hard else 1


if __name__ == "__main__":
    sys.exit(main())
