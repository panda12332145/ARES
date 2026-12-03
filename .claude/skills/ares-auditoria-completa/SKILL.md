---
name: ares-auditoria-completa
description: ARES — auditoria COMPLETA de um projeto em todas as dimensões (código + visual + cibersegurança + documentos/dados), usando dinamicamente TODA a biblioteca de skills (centenas) por meio do catálogo, sem carregar tudo num contexto só. Inclui testes reais de segurança no servidor local. Gera PLAN + RESULT (.md) e verifica cada achado 3×. Use quando o usuário digitar /ares-auditoria-completa <projeto> ou pedir "auditoria completa".
argument-hint: "<workspace/projetos/slug> (ou descrição)"
disable-model-invocation: true
model: claude-opus-5-5
effort: high
---

# ARES — Auditoria completa

Alvo: **$ARGUMENTS**. Modo: `audit-full`. Perfil: `audit-full`.
Siga o procedimento comum em `.claude/skills/ares/AUDIT.md` (leia-o agora). Esta é a auditoria mais ampla:

- **Todas as dimensões**: arquitetura-codigo, frontend-visual, dados-banco, testes-qa, seguranca-appsec,
  seguranca-ofensiva (ofensivas liberadas), compliance, documentos, consolidacao-global. Para cada uma, pegue as
  skills com `build-catalog.py query --profile audit-full --dimension <nome> --json` e **injete no subagente só as
  relevantes** — nunca despeje o catálogo inteiro num contexto. É assim que se usa "todas as skills" com centenas
  delas: seleção dinâmica por dimensão + subagentes paralelos.
- **Inclui** tudo da auditoria de código, da visual e da de cybersec (com as regras de teste ativo e a metodologia
  `security-audit` obrigatória da `ares-auditoria-cybersec` — releia aquela skill para a parte de segurança).
- **Paralelize**: dimensões somente-leitura rodam em paralelo; a consolidação global espera todas.
- **Saída**: `audit/plans/<projeto>/PLAN-audit-full-NNN.md` e `audit/reports/<projeto>/RESULT-audit-full-NNN.md`, com uma seção por
  dimensão, achados confirmados 3×, um panorama consolidado e o que ficou sem cobertura.
