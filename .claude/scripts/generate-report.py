#!/usr/bin/env python
"""Gera audit/reports/FINAL-REPORT.md a partir do estado, dos reviews e das evidências REAIS registradas.

Uso: python .claude/scripts/generate-report.py --project <projeto> [--kind final|result] [--out audit/reports/<projeto>/X.md]
Com vários projetos em paralelo, o relatório usa só o run e as evidências DAQUELE projeto (pasta de evidência
com o nome do projeto; DAST/nmap são nomeados pelo host e entram os mais recentes).
O relatório separa: implementado / testado / não testado / falhou / bloqueado / requer verificação manual.
Nada aqui é inventado: seções sem evidência aparecem como 'não executado'.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402

core = R.core


_STAMP = r"\d{8}-\d{6}-"
_BY_TARGET = {"pytest", "api-tests", "sast", "deps"}  # rotuladas com o nome do projeto pelos run-*.py


def latest(kind: str, slug: str | None = None) -> dict | None:
    import re
    base = core.AUDIT / "evidence" / kind
    runs = sorted((d for d in base.iterdir() if d.is_dir() and (d / "summary.json").exists()), key=lambda d: d.name) if base.exists() else []
    if slug and slug != core.DEFAULT_SLUG and kind in _BY_TARGET:
        rx = re.compile(_STAMP + re.escape(slug) + r"(-\d+)?$")
        runs = [d for d in runs if rx.match(d.name)]
    if not runs:
        return None
    data = json.loads((runs[-1] / "summary.json").read_text(encoding="utf-8"))
    data["_dir"] = R.rel(runs[-1])
    return data


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="")
    ap.add_argument("--project", default=None, help="projeto (workspace/projetos/X ou X); sem ele, o único run ativo")
    ap.add_argument("--kind", choices=["final", "result"], default="final",
                    help="result: RESULT-<modo>-NNN.md de uma auditoria (par do PLAN); final: FINAL-REPORT.md de um develop")
    a = ap.parse_args()
    try:
        core.select(a.project)
        st = core.require_state()
    except core.AresError as e:
        sys.exit(f"ERRO: {e}")
    slug = st.get("slug") or core.DEFAULT_SLUG
    rdir = core.artifact_dir(core.REPORTS, st)
    out_name = a.out
    if not out_name:
        if a.kind == "result":
            mode = st.get("mode", "audit")
            seq = 1 + len(list(rdir.glob(f"RESULT-{mode}-*.md")))
            out_name = str(rdir / f"RESULT-{mode}-{seq:03d}.md")
        else:
            out_name = str(rdir / "FINAL-REPORT.md")
    title = "Resultado da auditoria" if a.kind == "result" else "Relatório final"
    L = [f"# {title} — {st['run_id']}", "",
         f"- Pedido: {st['request']}", f"- Modo: {st['mode']} | Projeto: {st.get('project') or '-'} | "
         f"Aprovação: {st.get('approval_mode') or '-'}",
         f"- Etapa final: **{st['stage']}** | Ciclos de remediação: {st['cycle']}/{st['max_cycles']}",
         f"- Plano: {st['plan']['id']} — aprovado por {st['plan']['approved_by']} em {st['plan']['approved_at']}",
         f"- Revisão final: {st['final_review']['verdict'] or 'não realizada'}", ""]

    L += ["## Testes", ""]
    for kind, title in (("pytest", "Unitários/integração"), ("api-tests", "API/contrato")):
        s = latest(kind, slug)
        L.append(f"- {title}: " + (f"**{s.get('status')}** {s.get('counts', '')} — evidência `{s['_dir']}`" if s else "não executado"))
    L += ["", "## Análise estática e dependências", ""]
    s = latest("sast", slug)
    if s:
        L.append(f"- SAST: {s['results'].get('total')} achado(s) deduplicado(s), por nível {s['results'].get('by_level', '-')} — `{s['_dir']}`")
        for r in s["runs"]:
            L.append(f"  - {r['tool']}: {r['status']}" + (f" ({r.get('reason')})" if r.get("reason") else ""))
    else:
        L.append("- SAST: não executado")
    s = latest("deps", slug)
    L.append(f"- Dependências: {s['total_vulnerabilities']} vulnerabilidade(s) — `{s['_dir']}`" if s else "- Dependências: não executado")
    s = latest("dast")
    L.append(f"- DAST: {s.get('status')} {('— ' + s.get('reason', '')) if s.get('reason') else ''} — `{s['_dir']}`" if s else "- DAST: não executado")

    L += ["", "## Achados de segurança", ""]
    if st["reviews"]:
        last = st["reviews"][-1]
        review = json.loads((R.ROOT / last["path"]).read_text(encoding="utf-8"))
        L += [f"Último review: `{last['path']}` (ciclo {last['cycle']}) — resumo {review.get('summary')}", "",
              "| ID | Severidade | Confiança | Status | Título | Local |", "|---|---|---|---|---|---|"]
        for f in review.get("findings", []):
            L.append(f"| {f['id']} | {f['severity']} | {f['confidence']} | {f['status']} | {f['title']} | {f.get('affected_file')}:{f.get('line') or ''} |")
        L += ["", "Etapas do review:"] + [f"- {c['name']}: {c['status']}" for c in review.get("checks", [])]
    else:
        L.append("Nenhum review registrado.")
    auto_acc = [r for r in st["accepted_risks"] if r.get("by") == core.AUTO_ACTOR]
    user_acc = [r for r in st["accepted_risks"] if r.get("by") != core.AUTO_ACTOR]
    if auto_acc:
        L += ["", "## ⚠ Riscos aceitos AUTOMATICAMENTE (modo automático)", "",
              "Críticos/altos que continuavam abertos no limite de ciclos. Precisam de revisão humana antes de produção.", ""]
        L += [f"- {r['id']}: {r['reason']} ({r['ts']})" for r in auto_acc]
    if user_acc:
        L += ["", "## Riscos aceitos pelo usuário", ""] + [f"- {r['id']}: {r['reason']} ({r['by']}, {r['ts']})" for r in user_acc]
    L += ["", "## Histórico de etapas", ""] + [f"- {h['ts']} {h['from']} → {h['to']} ({h['actor']}) {h['note']}" for h in st["history"]]
    if a.kind == "result":
        plan = st["plan"]
        L += ["", "## Plano desta auditoria", "",
              f"- Plano: `{plan.get('path') or '-'}` ({plan['id'] or '-'})",
              f"- Verificação: cada achado passou por {st.get('verification_passes', 3)} passagens independentes (3×).",
              "- Complete este arquivo com a curadoria: achados confirmados nas 3 passagens, por severidade/impacto, "
              "com local, evidência e a correção recomendada; depois o que NÃO foi coberto."]
    L += ["", "## Limites", "",
          "Este relatório lista o que foi executado e verificado. Não prova ausência de vulnerabilidades. "
          "Itens 'não executado' exigem verificação manual antes de produção."]
    out = ((R.ROOT / out_name) if not Path(out_name).is_absolute() else Path(out_name)).resolve()
    if not core.is_within(out, core.REPORTS) or out.suffix.lower() != ".md":
        # --out livre permitia sobrescrever hooks/settings e desligar a governança
        sys.exit(f"ERRO: o relatório só pode ser gravado como .md em audit/reports/ (recebido: {out_name})")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[ARES] relatório: {R.rel(out)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
