"""Catálogo da biblioteca de skills do ARES (.claude/skills-library) — só stdlib.

A biblioteca NÃO é auto-carregada pelo Claude Code (fica fora de .claude/skills/). O orquestrador e o planner
consultam este catálogo, escolhem as skills de cada tarefa e injetam o SKILL.md no briefing do subagente.

Uso:
  python .claude/scripts/build-catalog.py build                # reindexa a biblioteca e recalcula os sha256
  python .claude/scripts/build-catalog.py check                # confere os arquivos contra o catálogo (exit 1 se divergir)
  python .claude/scripts/build-catalog.py query [filtros]      # lista skills para um perfil/tarefa
      --category development|cybersecurity|documents|data     (repetível)
      --subcategory frontend|offensive|...                     (repetível)
      --tag <t>            (repetível; casa qualquer uma)
      --text <termo>       (busca em nome/resumo/descrição)
      --profile <modo>     (usa manifests/audit-profiles.json; ex.: audit-code)
      --dimension <nome>   (com --profile: só aquela dimensão)
      --allow-offensive    (sem isto, skills offensive:true nunca são listadas)
      --limit N  --json
  python .claude/scripts/build-catalog.py show <id>            # mostra a entrada e o caminho do SKILL.md

Regras: offensive == (subcategory == "offensive"). Skills ofensivas só são liberadas no modo audit-cybersec
(o hook skill-gate.py confere isso no momento do uso).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / ".claude" / "skills-library"
CATALOG = ROOT / "manifests" / "skills-catalog.json"
PROFILES = ROOT / "manifests" / "audit-profiles.json"
SKIP = {"__pycache__", ".DS_Store"}


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for b in iter(lambda: f.read(1 << 16), b""):
            h.update(b)
    return h.hexdigest()


def load_catalog() -> dict:
    if not CATALOG.exists():
        return {"skills": []}
    return json.loads(CATALOG.read_text(encoding="utf-8"))


def frontmatter(md: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    if not md.exists():
        return out
    text = md.read_text(encoding="utf-8", errors="replace")
    m = re.match(r"^﻿?---\s*\n(.*?)\n---\s*\n", text, re.S)
    if not m:
        return out
    block = m.group(1)
    for key in ("name", "description"):
        mm = re.search(rf"^{key}:\s*(.*)$", block, re.M)
        if not mm:
            continue
        val = mm.group(1).strip()
        if val in (">", "|", ">-", "|-"):  # bloco dobrado: junta as linhas indentadas seguintes
            after = block[mm.end():].splitlines()
            parts = []
            for ln in after:
                if ln.startswith((" ", "\t")):
                    parts.append(ln.strip())
                elif ln.strip():
                    break
            val = " ".join(parts)
        out[key] = val.strip().strip('"').strip("'")
    return out


def skill_dirs() -> list[Path]:
    # biblioteca organizada em <categoria>/<subcategoria>/<slug>/
    return sorted(p for p in LIB.glob("*/*/*") if p.is_dir())


def files_of(d: Path) -> dict[str, str]:
    res = {}
    for p in sorted(d.rglob("*")):
        if p.is_file() and not any(part in SKIP for part in p.parts) and p.suffix != ".pyc":
            res[p.relative_to(d).as_posix()] = sha256(p)
    return res


def cmd_build(_a) -> int:
    old = {e["id"]: e for e in load_catalog().get("skills", [])}
    entries = []
    for d in skill_dirs():
        cat, sub, slug = d.relative_to(LIB).parts
        sid = f"{cat}/{sub}/{slug}"
        fm = frontmatter(d / "SKILL.md")
        prev = old.get(sid, {})
        offensive = sub == "offensive"
        e = {
            "id": sid,
            "name": fm.get("name") or prev.get("name") or slug,
            "category": cat,
            "subcategory": sub,
            "offensive": offensive,
            "risk": "alto" if offensive else prev.get("risk", "baixo"),
            "tags": sorted(set(prev.get("tags", [])) | {cat, sub} | ({"offensive"} if offensive else set())),
            "summary_pt": prev.get("summary_pt", ""),
            "description": (fm.get("description") or prev.get("description", ""))[:600],
            "source": prev.get("source", "local"),
            "license": prev.get("license", ""),
            "has_scripts": any(p.suffix in {".py", ".sh", ".js", ".mjs", ".ts", ".cjs", ".ps1"} for p in d.rglob("*")),
            "path": d.relative_to(ROOT).as_posix(),
            "files": files_of(d),
        }
        if prev.get("note"):
            e["note"] = prev["note"]
        entries.append(e)
    cats: dict[str, int] = {}
    subs: dict[str, int] = {}
    for e in entries:
        cats[e["category"]] = cats.get(e["category"], 0) + 1
        k = f"{e['category']}/{e['subcategory']}"
        subs[k] = subs.get(k, 0) + 1
    cat = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "generator": ".claude/scripts/build-catalog.py build",
        "count": len(entries),
        "by_category": dict(sorted(cats.items())),
        "by_subcategory": dict(sorted(subs.items())),
        "offensive_count": sum(e["offensive"] for e in entries),
        "notes": [
            "Biblioteca NÃO auto-carregada: o orquestrador consulta este catálogo e injeta o SKILL.md no subagente.",
            "Skills com offensive:true só podem ser usadas no modo audit-cybersec, contra alvo de targets.yaml.",
            "files: sha256 de cada arquivo, conferido por 'build-catalog.py check' e pelo skill-integrity. Não editar à mão.",
        ],
        "skills": entries,
    }
    tmp = CATALOG.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(cat, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(CATALOG)
    print(f"[ARES] catálogo: {len(entries)} skills · {cat['by_category']} · ofensivas {cat['offensive_count']}")
    return 0


def verify() -> list[str]:
    problems: list[str] = []
    cat = load_catalog()
    seen = set()
    for e in cat.get("skills", []):
        d = ROOT / e["path"]
        seen.add(e["id"])
        if not d.is_dir():
            problems.append(f"{e['id']}: pasta ausente")
            continue
        if e["offensive"] != (e["subcategory"] == "offensive"):
            problems.append(f"{e['id']}: flag offensive inconsistente com a pasta")
        actual = files_of(d)
        for rel, h in e["files"].items():
            if rel not in actual:
                problems.append(f"{e['id']}: arquivo removido {rel}")
            elif actual[rel] != h:
                problems.append(f"{e['id']}: arquivo alterado {rel}")
        for rel in actual.keys() - e["files"].keys():
            problems.append(f"{e['id']}: arquivo novo não registrado {rel}")
    for d in skill_dirs():
        sid = "/".join(d.relative_to(LIB).parts)
        if sid not in seen:
            problems.append(f"{sid}: skill na biblioteca fora do catálogo")
    return problems


def cmd_check(_a) -> int:
    probs = verify()
    if probs:
        print(f"[ARES] catálogo DIVERGENTE ({len(probs)}):")
        for p in probs[:50]:
            print("  -", p)
        return 1
    print(f"[ARES] catálogo íntegro: {load_catalog().get('count', 0)} skills conferidas.")
    return 0


def load_profiles() -> dict:
    if not PROFILES.exists():
        sys.exit(f"ERRO: {PROFILES.relative_to(ROOT)} não existe.")
    return json.loads(PROFILES.read_text(encoding="utf-8"))


def matches(e: dict, cats, subs, tags, text) -> bool:
    if cats and e["category"] not in cats:
        return False
    if subs and e["subcategory"] not in subs:
        return False
    if tags and not (set(tags) & set(e.get("tags", []))):
        return False
    if text:
        blob = f"{e['name']} {e.get('summary_pt','')} {e.get('description','')}".lower()
        if not all(t.lower() in blob for t in text):
            return False
    return True


def cmd_query(a) -> int:
    skills = load_catalog().get("skills", [])
    selectors = []
    allow_off = a.allow_offensive
    if a.profile:
        prof = load_profiles().get("profiles", {}).get(a.profile)
        if not prof:
            sys.exit(f"ERRO: perfil desconhecido: {a.profile}")
        allow_off = allow_off and prof.get("allow_offensive", False)
        for dim in prof.get("dimensions", []):
            if a.dimension and dim["name"] != a.dimension:
                continue
            selectors.append((dim["name"], dim.get("categories", []), dim.get("subcategories", []),
                              dim.get("tags", []), dim.get("text", [])))
    else:
        selectors.append(("query", a.category or [], a.subcategory or [], a.tag or [], a.text or []))
    out = []
    for name, cats, subs, tags, text in selectors:
        for e in skills:
            if e["offensive"] and not allow_off:
                continue
            if matches(e, cats, subs, tags, text):
                out.append({"dimension": name, "id": e["id"], "name": e["name"], "risk": e["risk"],
                            "offensive": e["offensive"], "path": e["path"] + "/SKILL.md",
                            "summary_pt": e.get("summary_pt", "")})
    if a.limit:
        out = out[: a.limit]
    if a.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
    else:
        for o in out:
            flag = " [OFENSIVA]" if o["offensive"] else ""
            print(f"{o['dimension']:<16} {o['id']:<60} {o['risk']:<6}{flag}")
        print(f"[ARES] {len(out)} skills selecionadas.")
    return 0


def cmd_show(a) -> int:
    for e in load_catalog().get("skills", []):
        if e["id"] == a.id or e["id"].endswith("/" + a.id):
            print(json.dumps({k: v for k, v in e.items() if k != "files"}, ensure_ascii=False, indent=1))
            print(f"SKILL.md: {e['path']}/SKILL.md  ({len(e['files'])} arquivos)")
            return 0
    print(f"[ARES] skill não encontrada: {a.id}")
    return 1


def main() -> int:
    for _s in (sys.stdout, sys.stderr):
        try:
            _s.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
        except Exception:
            pass
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("build").set_defaults(fn=cmd_build)
    sp.add_parser("check").set_defaults(fn=cmd_check)
    q = sp.add_parser("query")
    q.add_argument("--category", action="append")
    q.add_argument("--subcategory", action="append")
    q.add_argument("--tag", action="append")
    q.add_argument("--text", action="append")
    q.add_argument("--profile")
    q.add_argument("--dimension")
    q.add_argument("--allow-offensive", action="store_true")
    q.add_argument("--limit", type=int, default=0)
    q.add_argument("--json", action="store_true")
    q.set_defaults(fn=cmd_query)
    s = sp.add_parser("show")
    s.add_argument("id")
    s.set_defaults(fn=cmd_show)
    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
