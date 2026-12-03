"""ARES core: state machine, paths and helpers shared by the CLI (ares.py) and the hooks.

Stdlib only, so hooks run on any Python 3.10+ without the tools venv.

Várias execuções ao mesmo tempo, uma por projeto: o estado de cada uma fica em audit/runs/<slug>/state.json
(slug = pasta em workspace/projetos/, ou "geral" quando o run não tem projeto). Só este módulo escreve esses
arquivos. Cada sessão do Claude Code fica ligada ao projeto em que está trabalhando (audit/sessions/<id>.json),
para que hooks e frases do usuário atuem no run certo sem atrapalhar as outras conversas.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# ---------------------------------------------------------------- paths
CODE_ROOT = Path(__file__).resolve().parents[2]


def ares_root() -> Path:
    env = os.environ.get("ARES_ROOT")
    if env:
        return Path(env).resolve()
    return CODE_ROOT


ROOT = ares_root()
AUDIT = ROOT / "audit"
RUNS = AUDIT / "runs"          # audit/runs/<slug>/{state.json, hook-state.json}
SESSIONS = AUDIT / "sessions"  # audit/sessions/<session_id>.json -> {"slug": ...}
RUN_IDS = AUDIT / "run-ids"    # marcadores criados com O_EXCL: run_id único mesmo com sessões em paralelo
LEGACY_STATE_FILE = AUDIT / "state.json"  # formato antigo (um run só); migrado na primeira leitura
WORKSPACE = ROOT / "workspace" / "projetos"
PLANS = AUDIT / "plans"
FINDINGS = AUDIT / "findings"
REPORTS = AUDIT / "reports"
EVIDENCE = AUDIT / "evidence"
DEFAULT_SLUG = "geral"  # run sem --project
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")

# develop = /ares <pedido> (cria + verifica); audit = legado; audit-* = comandos de auditoria do ARES v2
MODES = ["develop", "audit", "audit-full", "audit-code", "audit-visual", "audit-cybersec"]
AUDIT_MODES = {"audit", "audit-full", "audit-code", "audit-visual", "audit-cybersec"}
# skills ofensivas da biblioteca só podem ser usadas nestes modos (hook skill-gate.py)
OFFENSIVE_MODES = {"audit-cybersec", "audit-full"}
# Modo de aprovação, escolhido pelo USUÁRIO no início de cada execução (antes de o plano ser registrado):
#   manual = o usuário aprova o plano, aceita riscos e desbloqueia (comportamento original);
#   auto   = o usuário pré-autoriza tudo: o plano é aprovado ao ser registrado, os testes ativos contra
#            targets.yaml dispensam confirmação e, no limite de ciclos, os críticos/altos restantes são aceitos
#            como risco automaticamente (e aparecem no relatório). Os bloqueios de segurança continuam valendo.
APPROVAL_MODES = ("manual", "auto")
AUTO_ACTOR = "auto-mode"
# cada achado/dimensão passa por 3 verificações independentes (descobridor + 2 verificadores)
VERIFICATION_PASSES = 3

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
    "planning": "Gere o plano com a skill ares-plan e registre: python .claude/scripts/ares.py --project <projeto> submit-plan audit/plans/<projeto>/PLAN-NNN.md",
    "choose_mode": ("Pergunte ao usuário como prosseguir e PARE: ele digita 'modo automatico' (o ARES aprova tudo "
                    "sozinho) ou 'modo manual' (pede aprovação em cada decisão, como antes)."),
    "awaiting_approval": "Apresente o plano e PARE. Só o usuário aprova, digitando: aprovo PLAN-NNN",
    "implementation": "Delegue as tarefas do plano aos agentes (ver manifests/routing.yaml). Ao terminar: ares.py advance --to testing",
    "testing": "Rode python .claude/scripts/run-tests.py --target <projeto> e registre: ares.py record-tests --result passed|failed --evidence <dir>",
    "security_review": "Rode a skill ares-review e registre: ares.py --project <projeto> record-review audit/findings/<projeto>/REVIEW-NNN.json",
    "remediation": "Escreva audit/plans/<projeto>/PLAN-NNN-REMEDIATION.md (ares-plan modo remediação), corrija com remediation-engineer, adicione testes de regressão e rode: ares.py advance --to testing",
    "final_review": "Rode o agente final-reviewer e registre: ares.py record-final --verdict approved|rejected --report <arquivo>",
    "done": "Concluído. Gere/mostre audit/reports/FINAL-REPORT.md.",
    "blocked": "Bloqueado: explique a causa ao usuário e PARE. Ele decide: 'aceito risco ARES-SEC-NNN', 'desbloquear ares +N' ou 'abortar ares'.",
    "aborted": "Execução abortada pelo usuário.",
}


# Transições que o orquestrador pode pedir com `advance`. Todo o resto acontece só por record-*, approve
# (usuário), accept-risk/unblock/abort (usuário). Em especial: nada sai de 'blocked' por advance.
ADVANCE_ALLOWED = {
    ("implementation", "testing"),
    ("remediation", "testing"),
    ("awaiting_approval", "planning"),  # pedir ajustes no plano
}


class AresError(Exception):
    pass


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with Path(p).open("rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def is_within(child: Path, parent: Path) -> bool:
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


def _stdin_is_console() -> bool:
    """True só para um console/terminal de verdade.

    No Windows, isatty() devolve True para o dispositivo NUL — e a ferramenta PowerShell do Claude roda com o stdin
    ligado ao NUL. Por isso, no Windows, exigimos GetConsoleMode (falha para NUL e para pipes).
    """
    try:
        if sys.stdin is None:
            return False
        if os.name == "nt":
            import ctypes
            import msvcrt
            handle = msvcrt.get_osfhandle(sys.stdin.fileno())
            mode = ctypes.c_uint32()
            return bool(ctypes.windll.kernel32.GetConsoleMode(handle, ctypes.byref(mode)))  # type: ignore[attr-defined]
        return sys.stdin.isatty()
    except Exception:  # noqa: BLE001 — sem console verificável = não interativo
        return False


def interactive_ok() -> bool:
    """Comandos privilegiados pelo terminal exigem um humano num console real.

    As ferramentas de shell do Claude não têm console, então ele não consegue aprovar pelo CLI. Sandboxes de teste
    (ARES_ROOT apontando para OUTRA pasta) podem liberar com ARES_TEST_NONINTERACTIVE=1 — isso nunca toca o estado real.
    """
    if _stdin_is_console():
        return True
    env_root = os.environ.get("ARES_ROOT")
    return (bool(env_root) and Path(env_root).resolve() != CODE_ROOT
            and os.environ.get("ARES_TEST_NONINTERACTIVE") == "1")


# ---------------------------------------------------------------- io
def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


# ---------------------------------------------------------------- runs por projeto
_selected: str | None = None  # slug escolhido pelo CLI (--project) para as funções deste processo


def slug_of(project: str | None) -> str:
    """'' -> geral; 'workspace/projetos/x[/...]', caminho absoluto ou 'x' -> 'x' (valida que fica no workspace)."""
    if not project:
        return DEFAULT_SLUG
    s = str(project).strip().strip("/\\")
    if _SLUG_RE.match(s) and "/" not in s and "\\" not in s:
        return s
    p = (ROOT / s) if not Path(s).is_absolute() else Path(s)
    p = p.resolve()
    if not is_within(p, WORKSPACE) or p == WORKSPACE.resolve():
        raise AresError(f"O projeto precisa ficar em workspace/projetos/<nome> (recebido: {project}).")
    slug = p.relative_to(WORKSPACE.resolve()).parts[0]
    if not _SLUG_RE.match(slug):
        raise AresError(f"Nome de projeto inválido: {slug}")
    return slug


def select(project: str | None) -> str | None:
    """Fixa o run deste processo (CLI). None = resolver sozinho (único run ativo)."""
    global _selected
    _selected = slug_of(project) if project else None
    return _selected


def state_file(slug: str) -> Path:
    return RUNS / slug / "state.json"


def hook_state_file(slug: str) -> Path:
    return RUNS / slug / "hook-state.json"


def _read_json(p: Path) -> dict | None:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _migrate_legacy() -> None:
    """audit/state.json (um run só) -> audit/runs/<slug>/state.json."""
    if not LEGACY_STATE_FILE.is_file():
        return
    st = _read_json(LEGACY_STATE_FILE)
    if st:
        try:
            slug = slug_of(st.get("project"))
        except AresError:
            slug = DEFAULT_SLUG
        st.setdefault("slug", slug)
        st.setdefault("approval_mode", "manual")  # runs antigos seguiam o fluxo manual
        if not state_file(slug).exists():
            _atomic_write(state_file(slug), st)
    try:
        LEGACY_STATE_FILE.unlink()
        (AUDIT / "hook-state.json").unlink(missing_ok=True)
    except OSError:
        pass


def list_states() -> list[dict]:
    _migrate_legacy()
    out = []
    if RUNS.is_dir():
        for f in sorted(RUNS.glob("*/state.json")):
            if (st := _read_json(f)) is not None:
                st.setdefault("slug", f.parent.name)
                out.append(st)
    return out


def active_states() -> list[dict]:
    return [s for s in list_states() if s.get("stage") not in TERMINAL]


def load_state(slug: str | None = None) -> dict | None:
    """Run do projeto `slug` (ou do selecionado pelo CLI). Sem projeto: o único run ativo; com vários, None."""
    slug = slug or _selected
    if slug:
        _migrate_legacy()
        st = _read_json(state_file(slug))
        if st is not None:
            st.setdefault("slug", slug)
        return st
    act = active_states()
    return act[0] if len(act) == 1 else None


def save_state(state: dict) -> None:
    state["updated_at"] = now()
    _atomic_write(state_file(state["slug"]), state)


def require_state() -> dict:
    st = load_state()
    if st is not None:
        return st
    if _selected:
        raise AresError(f"Nenhuma execução ARES no projeto '{_selected}'. Use: ares.py init \"<pedido>\" --project workspace/projetos/{_selected}")
    act = active_states()
    if len(act) > 1:
        raise AresError("Há várias execuções ativas; diga qual com --project <projeto>: "
                        + ", ".join(f"{s['slug']} ({s['stage']})" for s in act))
    raise AresError("Nenhuma execução ARES ativa. Use: ares.py init \"<pedido>\" --project workspace/projetos/<nome>")


def load_hook_state(slug: str) -> dict:
    return _read_json(hook_state_file(slug)) or {}


def save_hook_state(slug: str, data: dict) -> None:
    _atomic_write(hook_state_file(slug), data)


# ---------------------------------------------------------------- sessões (conversas do Claude Code)
_SID_RE = re.compile(r"^[A-Za-z0-9_-]{1,128}$")


def bind_session(session_id: str | None, slug: str) -> None:
    """Liga a conversa ao projeto em que ela está trabalhando (a última chamada ao ares.py com --project)."""
    if session_id and _SID_RE.match(session_id) and _SLUG_RE.match(slug):
        _atomic_write(SESSIONS / f"{session_id}.json", {"slug": slug, "ts": now()})


def session_slug(session_id: str | None) -> str | None:
    if not session_id or not _SID_RE.match(session_id):
        return None
    d = _read_json(SESSIONS / f"{session_id}.json")
    return d.get("slug") if d else None


def session_state(session_id: str | None) -> dict | None:
    """Run desta conversa. Conversa ligada -> o run do projeto dela; sem id de sessão (CLI/testes) -> o único ativo.
    Uma conversa com id mas ainda não ligada não herda o run de outra conversa."""
    if session_id:
        slug = session_slug(session_id)
        return load_state(slug) if slug else None
    return load_state()


def _new_run_id() -> str:
    year = datetime.now().year
    RUN_IDS.mkdir(parents=True, exist_ok=True)
    seq = 1 + len(list((AUDIT / "history").glob(f"state-ARES-{year}-*.json"))) + \
        len([s for s in list_states() if str(s.get("run_id", "")).startswith(f"ARES-{year}-")])
    while True:
        rid = f"ARES-{year}-{seq:03d}"
        try:
            os.close(os.open(RUN_IDS / rid, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return rid
        except FileExistsError:
            seq += 1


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
    if mode not in MODES:
        raise AresError(f"Modo desconhecido: {mode}. Use: {', '.join(MODES)}")
    slug = slug_of(project)
    if project:
        project = f"workspace/projetos/{slug}"
    # uma execução ativa POR PROJETO; projetos diferentes rodam em paralelo (cada conversa no seu)
    cur = load_state(slug)
    if cur and cur["stage"] not in TERMINAL and not force:
        raise AresError(f"Já existe execução ativa {cur['run_id']} no projeto '{slug}' em '{cur['stage']}'. "
                        "Conclua, aborte ou use --force. (Outros projetos podem rodar ao mesmo tempo.)")
    if cur and cur["stage"] not in TERMINAL and force and not interactive_ok():
        # descartar uma execução viva (ex.: bloqueada) é decisão do usuário, não do Claude
        raise AresError("init --force sobre execução ativa só pelo usuário num terminal (ou 'abortar ares' no chat).")
    if cur:  # archive previous run of this project
        arch = AUDIT / "history" / f"state-{cur['run_id']}.json"
        _atomic_write(arch, cur)
    state = {
        "run_id": _new_run_id(),
        "slug": slug,
        "request": request,
        "mode": mode,
        "approval_mode": None,  # escolhido pelo usuário: 'modo automatico' | 'modo manual'
        "project": project,
        "verification_passes": VERIFICATION_PASSES,
        "result_report": None,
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
    save_hook_state(slug, {})
    select(slug)
    return state


def artifact_dir(base: Path, st: dict) -> Path:
    """Planos/achados/relatórios de um projeto ficam em <base>/<slug>/ (o run 'geral' usa a própria <base>)."""
    slug = st.get("slug") or DEFAULT_SLUG
    return base if slug == DEFAULT_SLUG else base / slug


def _rel_dir(base: Path, st: dict) -> str:
    return _rel(artifact_dir(base, st)) + "/"


def _plan_path(path: str, st: dict) -> Path:
    p = (ROOT / path) if not Path(path).is_absolute() else Path(path)
    p = p.resolve()
    where = artifact_dir(PLANS, st)
    if not is_within(p, where):
        raise AresError(f"Os planos deste projeto ficam em {_rel_dir(PLANS, st)} (recebido: {path}).")
    if not p.is_file():
        raise AresError(f"Plano não encontrado: {p}")
    return p


def submit_plan(path: str) -> dict:
    st = require_state()
    p = _plan_path(path, st)
    m = re.search(r"(PLAN-\d+)", p.name)
    if not m:
        raise AresError("O nome do arquivo do plano deve conter PLAN-NNN (ex.: PLAN-003-audit-code.md)")
    if st["stage"] == "remediation":
        st["remediation_plans"].append({"id": m.group(1), "path": _rel(p), "sha256": sha256_file(p),
                                        "cycle": st["cycle"], "ts": now()})
        save_state(st)
        return st
    if st["stage"] not in {"planning", "awaiting_approval"}:
        raise AresError(f"submit-plan só em planning/awaiting_approval/remediation (atual: {st['stage']}).")
    if st.get("approval_mode") not in APPROVAL_MODES:
        raise AresError("Modo de aprovação ainda não escolhido. " + NEXT_STEP["choose_mode"])
    if st["stage"] == "awaiting_approval":
        _move(st, "planning", "plano substituído antes da aprovação")
    st["plan"].update({"id": m.group(1), "path": _rel(p), "sha256": sha256_file(p), "approved": False,
                       "approved_at": None, "approved_by": None})
    _move(st, "awaiting_approval", f"plano {m.group(1)}")
    save_state(st)
    if st["approval_mode"] == "auto":
        return approve(m.group(1), actor=AUTO_ACTOR)
    return st


def is_auto(st: dict | None) -> bool:
    return bool(st) and st.get("approval_mode") == "auto"


def _auto_accept_blocking(st: dict, why: str) -> None:
    """Modo automático no limite de ciclos: aceita os críticos/altos restantes (registrados, nunca escondidos)."""
    for fid in st["open_blocking"]:
        st["accepted_risks"].append({"id": fid, "reason": f"aceito automaticamente (modo automático): {why}",
                                     "by": AUTO_ACTOR, "ts": now()})
    st["open_blocking"] = []
    _move(st, "final_review", f"modo automático: riscos restantes aceitos ({why})", actor=AUTO_ACTOR)


def set_approval_mode(mode: str, actor: str = "user") -> dict:
    """Privileged: só o usuário escolhe (frase no chat via hook UserPromptSubmit, ou terminal real)."""
    if mode not in APPROVAL_MODES:
        raise AresError(f"Modo de aprovação desconhecido: {mode}. Use: {', '.join(APPROVAL_MODES)}")
    st = require_state()
    if st["stage"] in TERMINAL:
        raise AresError(f"Execução {st['run_id']} já terminou ({st['stage']}).")
    st["approval_mode"] = mode
    st["history"].append({"ts": now(), "from": st["stage"], "to": st["stage"], "actor": actor,
                          "note": f"modo de aprovação: {mode}"})
    save_state(st)
    if mode == "auto":
        # trocar para automático no meio do caminho resolve o que estava esperando o usuário
        if st["stage"] == "awaiting_approval" and st["plan"].get("id"):
            return approve(st["plan"]["id"], actor=AUTO_ACTOR)
        if st["stage"] == "blocked" and st["open_blocking"]:
            _auto_accept_blocking(st, "modo automático ativado com a execução bloqueada")
            save_state(st)
    return st


def plan_tampered(st: dict) -> str | None:
    """Depois de aprovado, o plano fica travado por hash: aprovar o ID não pode valer para outro conteúdo."""
    plan = st.get("plan") or {}
    if not plan.get("approved") or not plan.get("sha256") or not plan.get("path"):
        return None
    p = ROOT / plan["path"]
    if not p.is_file():
        return f"o plano aprovado {plan['id']} sumiu ({plan['path']})"
    if sha256_file(p) != plan["sha256"]:
        return f"o plano aprovado {plan['id']} foi alterado depois da aprovação ({plan['path']})"
    return None


def approve(plan_id: str, actor: str = "user") -> dict:
    """Privileged: called only by the UserPromptSubmit hook (user typed it) or by the user in a terminal."""
    st = require_state()
    if st["stage"] != "awaiting_approval":
        raise AresError(f"Nada aguardando aprovação (etapa atual: {st['stage']}).")
    if st["plan"]["id"] != plan_id:
        raise AresError(f"Plano pendente é {st['plan']['id']}, não {plan_id}.")
    p = ROOT / st["plan"]["path"]
    if st["plan"].get("sha256") and (not p.is_file() or sha256_file(p) != st["plan"]["sha256"]):
        raise AresError(f"{plan_id} mudou depois de submetido; peça para reapresentar o plano antes de aprovar.")
    st["plan"].update({"approved": True, "approved_at": now(), "approved_by": actor})
    _move(st, "implementation", f"{plan_id} aprovado", actor=actor)
    save_state(st)
    return st


def advance(to: str, note: str = "") -> dict:
    st = require_state()
    frm = st["stage"]
    if frm == "awaiting_approval" and to == "implementation":
        raise AresError("Só o usuário aprova o plano (digitando 'aprovo PLAN-NNN').")
    if to == "done":
        raise AresError("Use record-final --verdict approved para concluir.")
    if frm == "blocked":
        raise AresError("Execução bloqueada: só o usuário decide ('aceito risco ...', 'desbloquear ares +N' ou 'abortar ares').")
    if (frm, to) not in ADVANCE_ALLOWED:
        raise AresError(f"advance {frm} -> {to} não é permitido. Use o comando da etapa: {NEXT_STEP[frm]}")
    if why := plan_tampered(st):
        raise AresError(f"Integridade do plano: {why}. Reapresente o plano para nova aprovação.")
    if to == "testing" and frm == "remediation":
        cyc = st["cycle"]
        if not any(r["cycle"] == cyc for r in st["remediation_plans"]):
            raise AresError(f"Ciclo {cyc}: registre o plano de remediação antes (submit-plan audit/plans/<projeto>/PLAN-NNN-REMEDIATION.md).")
    _move(st, to, note)
    save_state(st)
    return st


EVIDENCE_TEST_KINDS = ("pytest", "api-tests")


def _check_test_evidence(result: str, evidence: str) -> None:
    """A evidência precisa ser um diretório gerado por run-tests.py / run-api-tests.py, com summary.json coerente."""
    p = ((ROOT / evidence) if not Path(evidence).is_absolute() else Path(evidence)).resolve()
    if not any(is_within(p, EVIDENCE / k) for k in EVIDENCE_TEST_KINDS):
        raise AresError(f"Evidência de teste precisa estar em audit/evidence/{{{','.join(EVIDENCE_TEST_KINDS)}}}/ (recebido: {evidence}).")
    if p.is_file():
        p = p.parent
    summ = p / "summary.json"
    if not summ.is_file():
        raise AresError(f"Evidência sem summary.json (gerado por run-tests.py/run-api-tests.py): {evidence}")
    try:
        data = json.loads(summ.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise AresError(f"summary.json ilegível em {evidence}: {e}") from e
    status = str(data.get("status", "")).lower()
    if result == "passed":
        counts = data.get("counts") or {}
        if status != "passed":
            raise AresError(f"A evidência diz status '{status or '?'}', não 'passed' ({evidence}).")
        if int(counts.get("tests", 0) or 0) <= 0:
            raise AresError(f"A evidência não registra nenhum teste executado ({evidence}).")
        if int(counts.get("failures", 0) or 0) or int(counts.get("errors", 0) or 0):
            raise AresError(f"A evidência registra falhas/erros ({evidence}).")


def record_tests(result: str, evidence: str = "") -> dict:
    st = require_state()
    if st["stage"] != "testing":
        raise AresError(f"record-tests só na etapa 'testing' (atual: {st['stage']}).")
    if result not in {"passed", "failed"}:
        raise AresError("result deve ser passed ou failed")
    if result == "passed" and not evidence:
        raise AresError("Testes aprovados exigem --evidence (diretório/arquivo com o resultado real).")
    if evidence:
        _check_test_evidence(result, evidence)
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
    if st["stage"] != "security_review":
        # registrar review em final_review permitia trocar os bloqueantes por um review "limpo"
        raise AresError(f"record-review só na etapa security_review (atual: {st['stage']}).")
    p = ((ROOT / path) if not Path(path).is_absolute() else Path(path)).resolve()
    if not is_within(p, artifact_dir(FINDINGS, st)):
        raise AresError(f"Os reviews deste projeto ficam em {_rel_dir(FINDINGS, st)} (recebido: {path}).")
    try:
        review = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise AresError(f"Review ilegível ({path}): {e}") from e
    if not isinstance(review, dict) or not isinstance(review.get("findings", []), list):
        raise AresError(f"Review fora do formato (esperado objeto com 'findings'): {path}")
    accepted = {r["id"] for r in st["accepted_risks"]}
    blocking = blocking_findings(review, accepted)
    st["reviews"].append({"id": review.get("review_id"), "path": _rel(p), "cycle": st["cycle"], "blocking": blocking, "ts": now()})
    st["open_blocking"] = blocking
    if st["stage"] == "security_review":
        if not blocking:
            _move(st, "final_review", f"{review.get('review_id')}: sem crítico/alto aberto")
        elif st["cycle"] >= st["max_cycles"] and is_auto(st):
            _auto_accept_blocking(st, f"limite de {st['max_cycles']} ciclos com {len(blocking)} crítico/alto aberto(s)")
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
        if not any(r.get("cycle") == st["cycle"] for r in st["reviews"]) and not st["accepted_risks"]:
            raise AresError("Não é possível aprovar sem um review de segurança registrado neste ciclo.")
        if why := plan_tampered(st):
            raise AresError(f"Integridade do plano: {why}.")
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


def _fill_project(text: str, slug: str) -> str:
    if slug == DEFAULT_SLUG:  # run sem projeto: artefatos na raiz de audit/<tipo>/
        return text.replace("--project <projeto> ", "").replace("<projeto>/", "")
    return text.replace("<projeto>", slug)


def overview_text() -> str:
    """Uma linha por execução ativa (todas as conversas/projetos)."""
    act = active_states()
    if not act:
        return "ARES: nenhuma execução ativa. Inicie com /ares <pedido> (um projeto por conversa; vários em paralelo)."
    lines = [f"ARES: {len(act)} execução(ões) ativa(s) — use --project <projeto> nos comandos:"]
    for s in act:
        am = {"auto": "automático", "manual": "manual"}.get(s.get("approval_mode"), "modo não escolhido")
        lines.append(f"  - {s['slug']}: {s['run_id']} | {s['stage']}{' (PAUSADO)' if s.get('paused') else ''} | {am}")
    return "\n".join(lines)


def status_text(st: dict | None) -> str:
    if not st:
        return overview_text()
    plan = st["plan"]
    am = st.get("approval_mode")
    am_txt = {"auto": "AUTOMÁTICO (o ARES aprova sozinho)", "manual": "manual (o usuário aprova)"}.get(am, "NÃO ESCOLHIDO")
    step = NEXT_STEP["choose_mode"] if am not in APPROVAL_MODES and st["stage"] not in TERMINAL else NEXT_STEP[st["stage"]]
    slug = st.get("slug") or DEFAULT_SLUG
    lines = [
        f"ARES {st['run_id']} | projeto: {slug} | etapa: {st['stage']}{' (PAUSADO)' if st.get('paused') else ''} | ciclo {st['cycle']}/{st['max_cycles']}",
        f"modo de aprovação: {am_txt}",
        f"pedido: {st['request'][:160]}",
        f"plano: {plan['id'] or '-'} ({'aprovado' if plan['approved'] else 'não aprovado'}"
        f"{' automaticamente' if plan.get('approved_by') == AUTO_ACTOR else ''})",
        f"testes: {st['tests']['last_result'] or '-'} | reviews: {len(st['reviews'])} | crítico/alto abertos: {', '.join(st['open_blocking']) or 'nenhum'}",
        f"próximo passo: {_fill_project(step, slug)}",
    ]
    auto_acc = [r["id"] for r in st.get("accepted_risks", []) if r.get("by") == AUTO_ACTOR]
    if auto_acc:
        lines.insert(-1, f"riscos aceitos automaticamente (citar no relatório): {', '.join(auto_acc)}")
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
