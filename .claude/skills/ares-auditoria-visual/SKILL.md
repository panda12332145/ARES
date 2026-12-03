---
name: ares-auditoria-visual
description: ARES — auditoria VISUAL/UX de um projeto. Usa dinamicamente as skills de frontend, QA e design para avaliar interface, usabilidade, acessibilidade, design system e a melhor aplicação visual do sistema. Gera PLAN + RESULT (.md) e verifica cada achado 3×. Use quando o usuário digitar /ares-auditoria-visual <projeto> ou pedir "auditoria visual".
argument-hint: "<workspace/projetos/slug> (ou descrição)"
disable-model-invocation: true
model: claude-opus-5-5
effort: high
---

# ARES — Auditoria visual

Alvo: **$ARGUMENTS**. Modo: `audit-visual`. Perfil: `audit-visual`.
Siga o procedimento comum em `.claude/skills/ares/AUDIT.md` (leia-o agora), com estas particularidades:

- **Foco**: hierarquia visual, consistência (tipografia, espaçamento, cor, componentes/design system), responsividade,
  estados (vazio/carregando/erro), usabilidade e fluxos, **acessibilidade** (WCAG/ARIA, contraste, teclado, foco),
  conteúdo e microcopy. Diga qual é a melhor aplicação visual para cada ponto fraco.
- **Dimensões**: ui-ux, acessibilidade, qa-visual, consolidacao — skills via
  `build-catalog.py query --profile audit-visual --dimension <nome> --json`.
- **Evidência visual**: se o projeto sobe local (porta em `manifests/targets.yaml`), capture telas com o ZAP
  (`run-dast.py`) ou Playwright (skills de qa) para desktop e mobile; sem app local, avalie o código do front e os
  componentes. Nada de testes ativos de segurança aqui.
- **Privacidade**: screenshots podem conter dados de cliente/CNPJ — guarde só em `audit/evidence/` e não publique.
- **Saída**: `audit/plans/<projeto>/PLAN-audit-visual-NNN.md` e `audit/reports/<projeto>/RESULT-audit-visual-NNN.md` (achados confirmados
  3×, por severidade de UX, com a tela/componente, evidência e a recomendação visual; mais o não coberto).
