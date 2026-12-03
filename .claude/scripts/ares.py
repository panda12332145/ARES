#!/usr/bin/env python
"""ARES controller CLI.

Vários projetos ao mesmo tempo (uma execução ativa por projeto, cada conversa no seu): todo comando aceita
--project <workspace/projetos/X | X>, antes ou depois do subcomando. Sem --project, vale o único run ativo.

Comandos para o Claude/orquestrador:
  init "<pedido>" [--mode develop|audit-full|audit-code|audit-visual|audit-cybersec] [--project workspace/projetos/X]
       [--max-cycles 5] [--force]   (--force sobre execução ativa: só o usuário num terminal)
  status [--json]
  submit-plan audit/plans/PLAN-001.md
  advance --to <etapa> [--note ...]
  record-tests --result passed|failed --evidence <caminho>
  record-review audit/findings/REVIEW-001.json
  record-final --verdict approved|rejected [--report audit/reports/FINAL-REPORT.md]

Comandos PRIVILEGIADOS (somente o usuário; o hook pre-tool-check bloqueia se o Claude tentar):
  approve PLAN-001 | accept-risk ARES-SEC-001 --reason "..." | unblock [--extra 2] | abort | pause | resume
  set-mode auto|manual
No chat, o usuário usa as frases: "modo automatico", "modo manual", "aprovo PLAN-001",
"aceito risco ARES-SEC-001 <motivo>", "desbloquear ares +2", "abortar ares", "pausar ares", "retomar ares".
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ares_core as core  # noqa: E402


PRIVILEGED = {"approve", "accept-risk", "unblock", "abort", "pause", "resume", "set-mode"}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="ares.py", description="Controlador de estado do ARES")
    ap.add_argument("--project", dest="gproject", default=None, help="projeto (workspace/projetos/X ou X)")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--project", dest="sproject", default=None, help="projeto (workspace/projetos/X ou X)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    _add = sub.add_parser
    sub.add_parser = lambda name, **kw: _add(name, parents=[common], **kw)  # type: ignore[method-assign]

    p = sub.add_parser("init"); p.add_argument("request"); p.add_argument("--mode", default="develop", choices=core.MODES)
    p.add_argument("--max-cycles", type=int, default=5); p.add_argument("--force", action="store_true")
    p = sub.add_parser("status"); p.add_argument("--json", action="store_true"); p.add_argument("--all", action="store_true")
    p = sub.add_parser("submit-plan"); p.add_argument("path")
    p = sub.add_parser("advance"); p.add_argument("--to", required=True, choices=core.STAGES); p.add_argument("--note", default="")
    p = sub.add_parser("record-tests"); p.add_argument("--result", required=True, choices=["passed", "failed"]); p.add_argument("--evidence", default="")
    p = sub.add_parser("record-review"); p.add_argument("path")
    p = sub.add_parser("record-final"); p.add_argument("--verdict", required=True, choices=["approved", "rejected"]); p.add_argument("--report", default="")
    # privileged
    p = sub.add_parser("approve"); p.add_argument("plan_id")
    p = sub.add_parser("accept-risk"); p.add_argument("finding_id"); p.add_argument("--reason", required=True)
    p = sub.add_parser("unblock"); p.add_argument("--extra", type=int, default=2)
    sub.add_parser("abort"); sub.add_parser("pause"); sub.add_parser("resume")
    p = sub.add_parser("set-mode"); p.add_argument("approval_mode", choices=core.APPROVAL_MODES)

    a = ap.parse_args(argv)
    project = a.sproject or a.gproject or os.environ.get("ARES_PROJECT") or ""
    if a.cmd in PRIVILEGED and not core.interactive_ok():
        print("ERRO: comando privilegiado — só o usuário, num terminal interativo, ou digitando no chat "
              "(ex.: 'aprovo PLAN-001', 'aceito risco ARES-SEC-001 <motivo>', 'desbloquear ares +2').", file=sys.stderr)
        return 3
    try:
        if a.cmd != "init":
            core.select(project or None)
        if a.cmd == "init":
            st = core.init_run(a.request, a.mode, project, a.max_cycles, a.force)
        elif a.cmd == "status":
            if a.all or (not project and len(core.active_states()) > 1):
                print(json.dumps(core.active_states(), indent=2, ensure_ascii=False) if a.json else core.overview_text())
                return 0
            st = core.load_state()
            print(json.dumps(st, indent=2, ensure_ascii=False) if a.json else core.status_text(st))
            return 0
        elif a.cmd == "submit-plan":
            st = core.submit_plan(a.path)
        elif a.cmd == "advance":
            st = core.advance(a.to, a.note)
        elif a.cmd == "record-tests":
            st = core.record_tests(a.result, a.evidence)
        elif a.cmd == "record-review":
            st = core.record_review(a.path)
        elif a.cmd == "record-final":
            st = core.record_final(a.verdict, a.report)
        elif a.cmd == "approve":
            st = core.approve(a.plan_id, actor="user-terminal")
        elif a.cmd == "accept-risk":
            st = core.accept_risk(a.finding_id, a.reason, actor="user-terminal")
        elif a.cmd == "unblock":
            st = core.unblock(a.extra, actor="user-terminal")
        elif a.cmd == "abort":
            st = core.abort(actor="user-terminal")
        elif a.cmd in ("pause", "resume"):
            st = core.set_paused(a.cmd == "pause")
        elif a.cmd == "set-mode":
            st = core.set_approval_mode(a.approval_mode, actor="user-terminal")
        else:  # pragma: no cover
            ap.error("comando desconhecido")
    except core.AresError as e:
        print(f"ERRO: {e}", file=sys.stderr)
        return 2
    print(core.status_text(st))
    return 0


if __name__ == "__main__":
    sys.exit(main())
