"""run-dast.py: ZAP automation plan, report parsing and target allowlist (no ZAP process needed)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys

from conftest import SCRIPTS

spec = importlib.util.spec_from_file_location("run_dast", SCRIPTS / "run-dast.py")
dast = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dast)


def job_types(plan):
    return [j["type"] for j in plan["jobs"]]


def test_baseline_plan_is_passive(tmp_path):
    plan = dast.build_plan("http://127.0.0.1:8000", "", False, 2, 10, tmp_path)
    assert job_types(plan) == ["spider", "passiveScan-wait", "report", "report"]
    assert "activeScan" not in job_types(plan)
    assert plan["env"]["contexts"][0]["includePaths"] == ["http://127.0.0.1:8000.*"]


def test_active_and_openapi_plan(tmp_path):
    plan = dast.build_plan("http://127.0.0.1:8000/", "http://127.0.0.1:8000/openapi.json", True, 1, 5, tmp_path)
    assert job_types(plan)[0] == "openapi" and "activeScan" in job_types(plan)
    active = next(j for j in plan["jobs"] if j["type"] == "activeScan")
    assert active["parameters"]["maxScanDurationInMins"] == 5


def test_summarize_traditional_json(tmp_path):
    report = tmp_path / "zap.json"
    report.write_text(json.dumps({"site": [{"alerts": [
        {"name": "Cookie No HttpOnly Flag", "riskcode": "1", "confidence": "2", "cweid": "1004", "count": "3",
         "instances": [{"uri": "http://127.0.0.1:8765/"}]},
        {"name": "Cross Site Scripting (Reflected)", "riskcode": "3", "confidence": "2", "cweid": "79", "count": "1",
         "instances": [{"uri": "http://127.0.0.1:8765/search?q=x"}]},
    ]}]}), encoding="utf-8")
    s = dast.summarize(report)
    assert s["by_risk"] == {"low": 1, "high": 1}
    assert s["alerts"][0]["risk"] == "high" and s["alerts"][0]["cwe"] == "CWE-79"


def test_unauthorized_target_refused_before_running(ares):
    r = subprocess.run([sys.executable, str(SCRIPTS / "run-dast.py"), "--url", "https://example.com"],
                       env=ares.env, capture_output=True, text=True, encoding="utf-8")
    assert r.returncode != 0 and "não autorizado" in r.stderr
    assert not (ares.root / "audit" / "evidence" / "dast").exists()
