---
name: ares-auditoria-cybersec
description: ARES — auditoria de CIBERSEGURANÇA completa (Blue + Red team) de um projeto. Audita o código e o sistema (SAST, dependências, OWASP, segredos, compliance LGPD/GDPR) E executa testes reais contra o servidor local (nmap, ZAP, Burp, OWASP) com aprovação do usuário. Libera as skills ofensivas. Gera PLAN + RESULT (.md) e repete cada verificação 3×. Use quando o usuário digitar /ares-auditoria-cybersec <projeto> ou pedir "auditoria de cybersec/segurança/pentest".
argument-hint: "<workspace/projetos/slug> (ou descrição)"
disable-model-invocation: true
model: claude-opus-5-5
effort: high
---

# ARES — Auditoria de cibersegurança (Blue + Red team)

Alvo: **$ARGUMENTS**. Modo: `audit-cybersec`. Perfil: `audit-cybersec`.
Siga o procedimento comum em `.claude/skills/ares/AUDIT.md` (leia-o agora). Particularidades deste modo:

## Metodologia obrigatória
A skill `security-audit` (Cloudflare) é **obrigatória** em toda análise: nomeie a fronteira de confiança e o
resultado observado de cada candidato, valide de forma adversarial (quem achou NÃO confirma), mantenha pistas
bloqueadas como needs-validation sem severidade, use as âncoras de severidade dela, recomende a menor correção na
fonte. O `ares-review` com a etapa `security_audit` continua valendo.

## Duas frentes
- **Blue team / defensivo (código e sistema)**: SAST (`run-sast.py`: Semgrep + CodeQL), dependências/supply chain
  (`run-deps.py`: pip-audit + OSV), auditoria OWASP (Top 10 / API Top 10 / ASVS / CWE), segredos, headers, config,
  compliance (LGPD/GDPR). Dimensões: appsec-codigo, owasp-defensivo, dependencias-supply-chain, compliance-lgpd-gdpr.
- **Red team / ofensivo (testes reais)**: dimensão `pentest-ofensivo` — as skills ofensivas
  (`skills-library/cybersecurity/offensive/`) ficam liberadas SÓ neste modo. Suba o servidor do projeto em
  **127.0.0.1** e teste de verdade: nmap (`run-nmap.py`), ZAP (`run-dast.py`), Burp (MCP `burp`, se conectado),
  fuzzing, BOLA/IDOR/BFLA, injeção, bypass de auth/rate-limit. Delegue ao agente `api-pentester`.

## Regras de teste ativo (inegociáveis)
- Alvo SÓ em `manifests/targets.yaml` (padrão localhost), nos dois modos. **Modo manual:** confirme com o usuário
  antes de qualquer teste ativo e antes de `run-dast.py --active`. **Modo automático:** o usuário já autorizou;
  rode sem perguntar. Dados descartáveis; nunca produção; nunca ler segredos reais.
- Nunca rode código do alvo fora de sandbox do SO (regra da security-audit); pista sem isso fica `unverified`.

## Triplo (3×), reforçado em cyber
Cada achado: 1 descobridor + **2 verificadores independentes** adversariais. Os testes ativos (nmap/ZAP/Burp)
rodam **3 vezes**; só vira `confirmed` o que reproduz nas 3. Evidência real por achado (requisição/resposta, saída
da ferramenta) — nunca invente saída de ferramenta nem exploração.

## Saída
`audit/plans/<projeto>/PLAN-audit-cybersec-NNN.md` (escopo, fronteiras de confiança, dimensões, skills/ferramentas, alvos
autorizados, plano dos testes ativos) e `audit/reports/<projeto>/RESULT-audit-cybersec-NNN.md` (achados confirmados 3× por
severidade com CWE/OWASP, evidência, impacto e correção; pistas needs-validation; o que não foi testado).
