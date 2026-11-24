#!/usr/bin/env python
"""SAST do ARES: Semgrep + CodeQL em PARALELO, SARIF mesclado (merge_sarif.py da Trail of Bits) e resumo.

Uso:
  python .claude/scripts/run-sast.py --target workspace/projetos/meu-app [--tools semgrep,codeql]
         [--mode important|all] [--langs python,javascript] [--semgrep-config p/xyz ...] [--label nome]

Evidência: audit/evidence/sast/<timestamp>/{raw/*.sarif, results.sarif, summary.json, summary.md, logs/*.log}
Nunca inventa resultado: ferramenta ausente ou com erro aparece como status 'not_run'/'error' no resumo.
"""
from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import _runlib as R  # noqa: E402

SEMGREP_BASE = ["p/security-audit", "p/owasp-top-ten", "p/secrets"]
SEMGREP_LANG = {"python": ["p/python"], "javascript": ["p/javascript", "p/typescript"], "java": ["p/java"],
                "go": ["p/golang"], "ruby": ["p/ruby"], "csharp": ["p/csharp"], "cpp": ["p/c"]}
CODEQL_SUPPORTED = {"python": "python", "javascript": "javascript", "java": "java", "csharp": "csharp", "go": "go", "ruby": "ruby"}
CODEQL_BUILD_NONE = {"java", "csharp"}  # build-mode none supported; go/ruby/python/js need no build


def semgrep(target: Path, langs: list[str], extra: list[str], out: Path, logs: Path) -> dict:
    exe = R.tool("semgrep")
    if not exe:
        return {"tool": "semgrep", "status": "not_run", "reason": "semgrep não instalado (rode install-tools.ps1)"}
    configs = list(dict.fromkeys(SEMGREP_BASE + [c for l in langs for c in SEMGREP_LANG.get(l, [])] + extra))
    cmd = [exe, "scan", "--metrics=off", "--disable-version-check", f"--jobs={R.CPU}", "--timeout=60",
           f"--sarif-output={out / 'semgrep.sarif'}", f"--json-output={logs / 'semgrep.json'}"]
    for c in configs:
        cmd += ["--config", c]
    cmd.append(".")  # run from the target so SARIF paths are project-relative (same as CodeQL)
    res = R.run(cmd, logs / "semgrep.log", cwd=target, timeout=3600)
    ok = res["returncode"] in (0, 1) and (out / "semgrep.sarif").exists()
    return {"tool": "semgrep", "status": "ok" if ok else "error", "configs": configs, **res}


def codeql_lang(target: Path, lang: str, out: Path, logs: Path, ram: int, threads: int) -> dict:
    exe = R.tool("codeql")
    if not exe:
        return {"tool": f"codeql-{lang}", "status": "not_run", "reason": "codeql não instalado (rode install-tools.ps1)"}
    db = R.work_dir("codeql-db", f"{target.name}-{lang}")
    create = [exe, "database", "create", str(db), f"--language={lang}", f"--source-root={target}",
              f"--threads={threads}", "--overwrite"]
    if lang in CODEQL_BUILD_NONE:
        create.append("--build-mode=none")
    r1 = R.run(create, logs / f"codeql-{lang}-create.log", timeout=7200)
    if r1["returncode"] != 0:
        return {"tool": f"codeql-{lang}", "status": "error", "stage": "database create", **r1}
    sarif = out / f"codeql-{lang}.sarif"
    suite = f"codeql/{lang}-queries:codeql-suites/{lang}-security-extended.qls"
    analyze = [exe, "database", "analyze", str(db), suite, "--format=sarif-latest", f"--output={sarif}",
               f"--threads={threads}", f"--ram={ram}", "--sarif-add-snippets"]
    r2 = R.run(analyze, logs / f"codeql-{lang}-analyze.log", timeout=7200)
    ok = r2["returncode"] == 0 and sarif.exists()
    return {"tool": f"codeql-{lang}", "status": "ok" if ok else "error", "suite": suite, "database": str(db), **r2}


def summarize(results_sarif: Path, raw_dir: Path | None = None) -> dict:
    sys.path.insert(0, str(R.SKILLS / "sarif-parsing" / "resources"))
    try:
        import sarif_helpers as sh  # Trail of Bits helper
        if results_sarif.exists():
            data = sh.load_sarif(results_sarif)
        else:  # merge failed: summarize the raw per-tool SARIF files directly
            data = sh.merge_sarif_files(*sorted((raw_dir or results_sarif.parent / "raw").glob("*.sarif")))
        findings = sh.deduplicate(sh.extract_findings(data))
        top = [{"rule": f.rule_id, "level": f.level, "file": (f.file_path or "").replace("\\", "/"), "line": f.start_line,
                "tool": f.tool_name, "message": (f.message or "")[:240]} for f in sh.sort_by_severity(findings)]
        return {"total": len(findings), "by_level": sh.count_by_level(findings), "by_rule": sh.count_by_rule(findings), "findings": top}
    except Exception as e:  # fallback: count raw results
        data = json.loads(results_sarif.read_text(encoding="utf-8"))
        n = sum(len(run.get("results", [])) for run in data.get("runs", []))
        return {"total": n, "note": f"resumo simplificado ({e})"}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--target", required=True)
    ap.add_argument("--tools", default="semgrep,codeql")
    ap.add_argument("--mode", default="all", choices=["all", "important"])
    ap.add_argument("--langs", default="auto")
    ap.add_argument("--semgrep-config", action="append", default=[])
    ap.add_argument("--label", default="")
    a = ap.parse_args()

    target = R.resolve_target(a.target)
    langs = R.detect_languages(target) if a.langs == "auto" else [l.strip() for l in a.langs.split(",") if l.strip()]
    tools = {t.strip() for t in a.tools.split(",")}
    ev = R.evidence_dir("sast", a.label or target.name)
    raw, logs = ev / "raw", ev / "logs"
    raw.mkdir(); logs.mkdir()

    cq_langs = [l for l in langs if l in CODEQL_SUPPORTED] if "codeql" in tools else []
    skipped = [l for l in langs if l not in CODEQL_SUPPORTED] if "codeql" in tools else []
    # share CPU/RAM between concurrent jobs
    jobs = (1 if "semgrep" in tools else 0) + len(cq_langs)
    threads = max(1, R.CPU // max(1, jobs))
    ram = max(2048, int(R.total_ram_mb() * 0.6 / max(1, len(cq_langs) or 1)))

    print(f"[ARES] SAST em {target} | linguagens: {langs or 'nenhuma'} | jobs paralelos: {jobs} | threads/job: {threads}")
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        futs = []
        if "semgrep" in tools:
            futs.append(pool.submit(semgrep, target, langs, a.semgrep_config, raw, logs))
        for l in cq_langs:
            futs.append(pool.submit(codeql_lang, target, CODEQL_SUPPORTED[l], raw, logs, ram, threads))
        runs = [f.result() for f in futs]
    for l in skipped:
        runs.append({"tool": f"codeql-{l}", "status": "not_run", "reason": "linguagem exige build manual (ver skill codeql)"})

    merged = ev / "results.sarif"
    if any(raw.glob("*.sarif")):
        merge_script = R.SKILLS / "semgrep" / "scripts" / "merge_sarif.py"
        m = R.run([R.venv_python(), str(merge_script), str(raw), str(merged)], logs / "merge.log")
        if m["returncode"] != 0 or not merged.exists():
            runs.append({"tool": "merge_sarif", "status": "error", **m})
    summary = {
        "target": R.rel(target), "languages": langs, "mode": a.mode, "evidence_dir": R.rel(ev),
        "runs": runs,
        "results": summarize(merged, raw) if any(raw.glob("*.sarif")) else {"total": None, "note": "nenhum SARIF produzido"},
    }
    R.write_json(ev / "summary.json", summary)
    lines = [f"# SAST — {summary['target']}", "", f"Evidência: `{summary['evidence_dir']}`", "", "| Ferramenta | Status | Tempo (s) | Log |", "|---|---|---|---|"]
    for r in runs:
        lines.append(f"| {r['tool']} | {r['status']} | {r.get('seconds', '-')} | {r.get('log', r.get('reason', ''))} |")
    res = summary["results"]
    lines += ["", f"Total de achados (deduplicados): **{res.get('total')}**", f"Por nível: {res.get('by_level', '-')}"]
    for f in res.get("findings", [])[:40]:
        lines.append(f"- [{f['level']}] `{f['rule']}` {f['file']}:{f['line']} — {f['message']}")
    (ev / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if all(r["status"] in ("ok", "not_run") for r in runs) else 1


if __name__ == "__main__":
    sys.exit(main())
