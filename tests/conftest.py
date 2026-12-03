"""Fixtures: an isolated ARES root (ARES_ROOT) so tests never touch the real audit/state.json."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
# summary.json no formato gerado por run-tests.py (record-tests agora valida status e contagens)
PASSED_SUMMARY = json.dumps({"runner": "pytest", "status": "passed",
                             "counts": {"tests": 3, "failures": 0, "errors": 0, "skipped": 0, "passed": 3}})
FAILED_SUMMARY = json.dumps({"runner": "pytest", "status": "failed",
                             "counts": {"tests": 3, "failures": 1, "errors": 0, "skipped": 0, "passed": 2}})
SCRIPTS = REPO / ".claude" / "scripts"
HOOKS = REPO / ".claude" / "hooks"


class Ares:
    def __init__(self, root: Path):
        self.root = root
        # ARES_TEST_NONINTERACTIVE só vale porque ARES_ROOT aponta para um sandbox (nunca toca o estado real):
        # libera os comandos privilegiados do CLI, que em uso real exigem um humano num terminal (TTY).
        self.env = {**os.environ, "ARES_ROOT": str(root), "PYTHONUTF8": "1", "ARES_TEST_NONINTERACTIVE": "1"}
        self.env.pop("ARES_MAINTENANCE", None)
        # Os testes antigos cobrem o fluxo original = modo MANUAL. Depois de cada `init` bem-sucedido, a fixture
        # escolhe esse modo (como o usuário faria). Testes do modo de aprovação usam default_mode=None.
        self.default_mode: str | None = "manual"

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(SCRIPTS / "ares.py"), *args], cwd=self.root, env=self.env,
                              capture_output=True, text=True, encoding="utf-8")

    def cli(self, *args: str) -> subprocess.CompletedProcess:
        r = self._run(*args)
        if args and args[0] == "init" and r.returncode == 0 and self.default_mode:
            proj = list(args[args.index("--project"):args.index("--project") + 2]) if "--project" in args else []
            m = self._run("set-mode", self.default_mode, *proj)
            assert m.returncode == 0, m.stderr
        return r

    def hook(self, name: str, payload: dict, *args: str, env: dict | None = None) -> dict:
        p = subprocess.run([sys.executable, str(HOOKS / name), *args], input=json.dumps(payload), cwd=self.root,
                           env={**self.env, **(env or {})}, capture_output=True, text=True, encoding="utf-8")
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout) if p.stdout.strip() else {}

    def state(self, slug: str = "geral") -> dict:
        """Estado do run do projeto `slug` (runs sem --project ficam em 'geral')."""
        return json.loads((self.root / "audit" / "runs" / slug / "state.json").read_text(encoding="utf-8"))

    def write(self, rel: str, text: str) -> Path:
        p = self.root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    # convenience: drive a run up to a stage
    def to_implementation(self) -> None:
        assert self.cli("init", "pedido de teste").returncode == 0
        self.write("audit/plans/PLAN-001.md", "# PLAN-001")
        assert self.cli("submit-plan", "audit/plans/PLAN-001.md").returncode == 0
        assert self.cli("approve", "PLAN-001").returncode == 0

    def to_security_review(self) -> None:
        self.to_implementation()
        assert self.cli("advance", "--to", "testing").returncode == 0
        self.write("audit/evidence/pytest/x/summary.json", PASSED_SUMMARY)
        r = self.cli("record-tests", "--result", "passed", "--evidence", "audit/evidence/pytest/x")
        assert r.returncode == 0, r.stderr


@pytest.fixture()
def ares(tmp_path: Path) -> Ares:
    for d in ("audit/plans", "audit/findings", "audit/history", "audit/evidence/pytest", "workspace/projetos/app", "manifests"):
        (tmp_path / d).mkdir(parents=True, exist_ok=True)
    (tmp_path / "manifests" / "targets.yaml").write_text("allowed_targets:\n  - http://127.0.0.1\n  - http://localhost\n", encoding="utf-8")
    return Ares(tmp_path)


def review(findings: list[dict], rid: str = "REVIEW-001") -> str:
    return json.dumps({"review_id": rid, "findings": findings})
