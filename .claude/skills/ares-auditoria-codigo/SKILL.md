---
name: ares-auditoria-codigo
description: ARES — auditoria de CÓDIGO de um projeto em workspace/projetos/. Usa dinamicamente as skills de API, backend, frontend, banco e testes para achar bugs, falhas de lógica, dívidas e melhorias. Gera PLAN + RESULT (.md) e verifica cada achado 3×. Use quando o usuário digitar /ares-auditoria-codigo <projeto> ou pedir "auditoria de código".
argument-hint: "<workspace/projetos/slug> (ou descrição)"
disable-model-invocation: true
model: claude-opus-5-5
effort: high
---

# ARES — Auditoria de código

Alvo: **$ARGUMENTS**. Modo da máquina de estados: `audit-code`. Perfil: `audit-code` em `manifests/audit-profiles.json`.
Siga o procedimento comum em `.claude/skills/ares/AUDIT.md` (leia-o agora), com estas particularidades:

- **Foco**: correção e qualidade — bugs, falhas de lógica, concorrência, tratamento de erro, contratos de API,
  camadas (router/service/repository), consistência de banco, cobertura e qualidade de testes, dívidas e melhorias.
  Reporte também a **menor correção na fonte** de cada achado (não altere o código: auditoria é só leitura).
- **Dimensões** (cada uma vira subagente(s) somente-leitura): api-design, backend-logic, frontend-code, database,
  tests-quality, code-review (consolidação). Pegue as skills de cada uma com
  `python .claude/scripts/build-catalog.py query --profile audit-code --dimension <nome> --json`.
- **Sem testes ativos nem skills ofensivas** (o hook bloqueia as ofensivas neste modo).
- **Ferramentas reais**: pode rodar `run-sast.py` e `run-tests.py` (sem `--active`) para embasar achados de código.
- **Saída**: `audit/plans/<projeto>/PLAN-audit-code-NNN.md` (o quê auditar, dimensões, skills escolhidas, critérios) e
  `audit/reports/<projeto>/RESULT-audit-code-NNN.md` (achados confirmados 3×, por severidade/impacto, com local, evidência e
  a correção sugerida; mais o que NÃO foi coberto).
