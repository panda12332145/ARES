"""ARES core: state machine, paths and helpers shared by the CLI (ares.py) and the hooks.

Stdlib only, so hooks run on any Python 3.10+ without the tools venv.
State lives in audit/state.json; only this module writes it.
"""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------- paths
def ares_root() -> Path:
    env = os.environ.get("ARES_ROOT")
    if env:
        return Path(env).resolve()
    return Path(__file__).resolve().parents[2]


ROOT = ares_root()
AUDIT = ROOT / "audit"
STATE_FILE = AUDIT / "state.json"
HOOK_STATE_FILE = AUDIT / "hook-state.json"
WORKSPACE = ROOT / "workspace" / "projetos"

# ---------------------------------------------------------------- stages
STAGES = [
    "planning",           # /ares-plan escrevendo o plano
    "awaiting_approval",  # plano pronto, esperando o USUÁRIO digitar "aprovo PLAN-NNN"
    "implementation",     # agentes implementadores trabalhando
    "testing",            # testes unitários/integração/API
    "security_review",    # /ares-review
    "remediation",        # correção dos achados (ciclo N)
    "final_review",       # revisão independente final
    "done",
    "blocked",            # limite de ciclos atingido ou decisão humana necessária
    "aborted",
]
TERMINAL = {"done", "aborted"}
# stages in which Claude may edit workspace/projetos
EDIT_STAGES = {"implementation", "testing", "remediation"}
# stages in which the Stop hook keeps Claude working
ACTIVE_STAGES = {"implementation", "testing", "security_review", "remediation", "final_review"}

TRANSITIONS = {
    "planning": {"awaiting_approval", "aborted"},
    "awaiting_approval": {"implementation", "planning", "aborted"},  # -> implementation only via approve()
    "implementation": {"testing", "blocked", "aborted"},
    "testing": {"security_review", "implementation", "remediation", "blocked", "aborted"},
    "security_review": {"remediation", "final_review", "blocked", "aborted"},
    "remediation": {"testing", "blocked", "aborted"},
    "final_review": {"done", "remediation", "blocked", "aborted"},
    "blocked": {"remediation", "final_review", "aborted"},
    "done": set(),
    "aborted": set(),
}
BLOCKING_SEVERITIES = {"critical", "high"}
OPEN_STATUSES = {"open", "persists", "reappeared", "unverified"}

NEXT_STEP = {
    "planning": "Gere o plano com a skill ares-plan e registre: python .claude/scripts/ares.py submit-plan audit/plans/PLAN-NNN.md",
    "awaiting_approval": "Apresente o plano e PARE. Só o usuário aprova, digitando: aprovo PLAN-NNN",
    "implementation": "Delegue as tarefas do plano aos agentes (ver manifests/routing.yaml). Ao terminar: ares.py advance --to testing",
    "testing": "Rode python .claude/scripts/run-tests.py --target <projeto> e registre: ares.py record-tests --result passed|failed --evidence <dir>",
    "security_review": "Rode a skill ares-review e registre: ares.py record-review audit/findings/REVIEW-NNN.json",
    "remediation": "Escreva audit/plans/PLAN-NNN-REMEDIATION.md (ares-plan modo remediação), corrija com remediation-engineer, adicione testes de regressão e rode: ares.py advance --to testing",
    "final_review": "Rode o agente final-reviewer e registre: ares.py record-final --verdict approved|rejected --report <arquivo>",
    "done": "Concluído. Gere/mostre audit/reports/FINAL-REPORT.md.",
    "blocked": "Bloqueado: explique a causa ao usuário e PARE. Ele decide: 'aceito risco ARES-SEC-NNN', 'desbloquear ares +N' ou 'abortar ares'.",
    "aborted": "Execução abortada pelo usuário.",
}


class AresError(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- io
def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def load_state() -> dict | None:
    if not STATE_FILE.exists():
        return None
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def save_state(state: dict) -> None:
    state["updated_at"] = now()
    _atomic_write(STATE_FILE, state)


def require_state() -> dict:
    st = load_state()
    if st is None:
        raise AresError("Nenhuma execução ARES ativa. Use: ares.py init \"<pedido>\"")
    return st


def load_hook_state() -> dict:
    try:
        return json.loads(HOOK_STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}


def save_hook_state(data: dict) -> None:
    _atomic_write(HOOK_STATE_FILE, data)


# ---------------------------------------------------------------- transitions
def _move(state: dict, to: str, note: str = "", actor: str = "claude") -> dict:
    frm = state["stage"]
    if to not in STAGES:
        raise AresError(f"Etapa desconhecida: {to}")
    if to not in TRANSITIONS[frm]:
        raise AresError(f"Transição inválida: {frm} -> {to}. Permitidas: {sorted(TRANSITIONS[frm])}")
    state["stage"] = to
    state["history"].append({"ts": now(), "from": frm, "to": to, "actor": actor, "note": note})
    return state


def init_run(request: str, mode: str = "develop", project: str = "", max_cycles: int = 5, force: bool = False) -> dict:
    cur = load_state()
    if cur and cur["stage"] not in TERMINAL and not force:
        raise AresError(f"Já existe execução ativa {cur['run_id']} em '{cur['stage']}'. Conclua, aborte ou use --force.")
    if cur:  # archive previous run
        arch = AUDIT / "history" / f"state-{cur['run_id']}.json"
        _atomic_write(arch, cur)
    year = datetime.now().year
    seq = 1 + len(list((AUDIT / "history").glob(f"state-ARES-{year}-*.json")))
    state = {
        "run_id": f"ARES-{year}-{seq:03d}",
        "request": request,
        "mode": mode,
        "project": project,
        "created_at": now(),
        "stage": "planning",
        "paused": False,
        "plan": {"id": None, "path": None, "approved": False, "approved_at": None, "approved_by": None},
        "remediation_plans": [],
        "cycle": 0,
        "max_cycles": max_cycles,
        "tests": {"last_result": None, "evidence": None, "runs": 0},
        "reviews": [],
        "open_blocking": [],
        "accepted_risks": [],
        "final_review": {"verdict": None, "report": None},
        "history": [{"ts": now(), "from": None, "to": "planning", "actor": "claude", "note": "init"}],
    }
    save_state(state)
    save_hook_state({})
    return state


def submit_plan(path: str) -> dict:
    st = require_state()
    p = (ROOT / path).resolve() if not Path(path).is_absolute() else Path(path)
    if not p.exists():
        raise AresError(f"Plano não encontrado: {p}")
    m = re.search(r"(PLAN-\d+)", p.name)
    if not m:
        raise AresError("O nome do arquivo do plano deve conter PLAN-NNN")
    if st["stage"] == "remediation":
        st["remediation_plans"].append({"id": m.group(1), "path": _rel(p), "cycle": st["cycle"], "ts": now()})
        save_state(st)
        return st
    st["plan"].update({"id": m.group(1), "path": _rel(p), "approved": False, "approved_at": None, "approved_by": None})
    _move(st, "awaiting_approval", f"plano {m.group(1)}")
    save_state(st)
    return st


def approve(plan_id: str, actor: str = "user") -> dict:
    """Privileged: called only by the UserPromptSubmit hook (user typed it) or by the user in a terminal."""
    st = require_state()
    if st["stage"] != "awaiting_approval":
        raise AresError(f"Nada aguardando aprovação (etapa atual: {st['stage']}).")
    if st["plan"]["id"] != plan_id:
        raise AresError(f"Plano pendente é {st['plan']['id']}, não {plan_id}.")
    st["plan"].update({"approved": True, "approved_at": now(), "approved_by": actor})
    _move(st, "implementation", f"{plan_id} aprovado", actor=actor)
    save_state(st)
    return st


def advance(to: str, note: str = "") -> dict:
    st = require_state()
    if to in {"implementation"} and st["stage"] == "awaiting_approval":
        raise AresError("Só o usuário aprova o plano (digitando 'aprovo PLAN-NNN').")
    if to == "done":
        raise AresError("Use record-final --verdict approved para concluir.")
    if to == "testing" and st["stage"] == "remediation":
        cyc = st["cycle"]
        if not any(r["cycle"] == cyc for r in st["remediation_plans"]):
            raise AresError(f"Ciclo {cyc}: registre o plano de remediação antes (submit-plan audit/plans/PLAN-NNN-REMEDIATION.md).")
    _move(st, to, note)
    save_state(st)
    return st


def record_tests(result: str, evidence: str = "") -> dict:
    st = require_state()
    if st["stage"] != "testing":
        raise AresError(f"record-tests só na etapa 'testing' (atual: {st['stage']}).")
    if result not in {"passed", "failed"}:
        raise AresError("result deve ser passed ou failed")
    if result == "passed" and not evidence:
        raise AresError("Testes aprovados exigem --evidence (diretório/arquivo com o resultado real).")
    if evidence and not (ROOT / evidence).exists() and not Path(evidence).exists():
        raise AresError(f"Evidência não encontrada: {evidence}")
    st["tests"].update({"last_result": result, "evidence": evidence, "runs": st["tests"]["runs"] + 1})
    _move(st, "security_review" if result == "passed" else ("remediation" if st["cycle"] else "implementation"),
          f"testes {result}")
    save_state(st)
    return st


def blocking_findings(review: dict, accepted: set[str]) -> list[str]:
    out = []
    for f in review.get("findings", []):
        sev = str(f.get("severity", "")).lower()
        status = str(f.get("status", "open")).lower()
        if sev in BLOCKING_SEVERITIES and status in OPEN_STATUSES and f.get("id") not in accepted:
            out.append(f["id"])
    return out


def record_review(path: str) -> dict:
    st = require_state()
    if st["stage"] not in {"security_review", "final_review"}:
        raise AresError(f"record-review só em security_review/final_review (atual: {st['stage']}).")
    p = (ROOT / path) if not Path(path).is_absolute() else Path(path)
    review = json.loads(p.read_text(encoding="utf-8"))
    accepted = {r["id"] for r in st["accepted_risks"]}
    blocking = blocking_findings(review, accepted)
    st["reviews"].append({"id": review.get("review_id"), "path": _rel(p), "cycle": st["cycle"], "blocking": blocking, "ts": now()})
    st["open_blocking"] = blocking
    if st["stage"] == "security_review":
        if not blocking:
            _move(st, "final_review", f"{review.get('review_id')}: sem crítico/alto aberto")
        elif st["cycle"] >= st["max_cycles"]:
            _move(st, "blocked", f"limite de {st['max_cycles']} ciclos com {len(blocking)} crítico/alto aberto(s)")
        else:
            st["cycle"] += 1
            _move(st, "remediation", f"ciclo {st['cycle']}: {len(blocking)} crítico/alto")
    save_state(st)
    return st


def record_final(verdict: str, report: str = "") -> dict:
    st = require_state()
    if st["stage"] != "final_review":
        raise AresError(f"record-final só em final_review (atual: {st['stage']}).")
    if verdict == "approved":
        if st["open_blocking"]:
            raise AresError(f"Não é possível aprovar com crítico/alto aberto: {st['open_blocking']}")
        if st["tests"]["last_result"] != "passed":
            raise AresError("Não é possível aprovar sem testes aprovados registrados.")
        st["final_review"] = {"verdict": "approved", "report": report}
        _move(st, "done", "revisão final aprovada")
    elif verdict == "rejected":
        st["final_review"] = {"verdict": "rejected", "report": report}
        if st["cycle"] >= st["max_cycles"]:
            _move(st, "blocked", "revisão final rejeitada e limite de ciclos atingido")
        else:
            st["cycle"] += 1
            _move(st, "remediation", f"revisão final rejeitada; ciclo {st['cycle']}")
    else:
        raise AresError("verdict deve ser approved ou rejected")
    save_state(st)
    return st


# ---------------------------------------------------------------- privileged (user only)
def accept_risk(finding_id: str, reason: str, actor: str = "user") -> dict:
    st = require_state()
    st["accepted_risks"].append({"id": finding_id, "reason": reason, "by": actor, "ts": now()})
    st["open_blocking"] = [f for f in st["open_blocking"] if f != finding_id]
    if st["stage"] == "blocked" and not st["open_blocking"]:
        _move(st, "final_review", "riscos remanescentes aceitos pelo usuário", actor=actor)
    save_state(st)
    return st


def unblock(extra_cycles: int = 2, actor: str = "user") -> dict:
    st = require_state()
    if st["stage"] != "blocked":
        raise AresError(f"Execução não está bloqueada (etapa: {st['stage']}).")
    st["max_cycles"] += extra_cycles
    st["cycle"] += 1
    _move(st, "remediation", f"desbloqueado pelo usuário (+{extra_cycles} ciclos)", actor=actor)
    save_state(st)
    return st


def abort(actor: str = "user") -> dict:
    st = require_state()
    _move(st, "aborted", "abortado pelo usuário", actor=actor)
    save_state(st)
    return st


def set_paused(paused: bool) -> dict:
    st = require_state()
    st["paused"] = paused
    st["history"].append({"ts": now(), "from": st["stage"], "to": st["stage"], "actor": "user", "note": "pausado" if paused else "retomado"})
    save_state(st)
    return st


# ---------------------------------------------------------------- misc
def _rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return str(p)


def status_text(st: dict | None) -> str:
    if not st:
        return "ARES: nenhuma execução ativa. Inicie com /ares <pedido>."
    plan = st["plan"]
    lines = [
        f"ARES {st['run_id']} | etapa: {st['stage']}{' (PAUSADO)' if st.get('paused') else ''} | ciclo {st['cycle']}/{st['max_cycles']}",
        f"pedido: {st['request'][:160]}",
        f"plano: {plan['id'] or '-'} ({'aprovado' if plan['approved'] else 'não aprovado'})",
        f"testes: {st['tests']['last_result'] or '-'} | reviews: {len(st['reviews'])} | crítico/alto abertos: {', '.join(st['open_blocking']) or 'nenhum'}",
        f"próximo passo: {NEXT_STEP[st['stage']]}",
    ]
    return "\n".join(lines)


def read_simple_yaml_list(path: Path, key: str) -> list[str]:
    """Tiny reader for 'key:\\n  - value' lists (avoids PyYAML in hooks)."""
    items, inside = [], False
    for line in path.read_text(encoding="utf-8").splitlines():
        if re.match(rf"^{re.escape(key)}:\s*$", line):
            inside = True
            continue
        if inside:
            m = re.match(r"^\s+-\s+['\"]?([^'\"#]+?)['\"]?\s*(#.*)?$", line)
            if m:
                items.append(m.group(1).strip())
            elif line.strip() and not line.startswith(" "):
                break
    return items
