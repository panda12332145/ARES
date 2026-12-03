---
name: ares-plan
description: ARES engineering planning template. Use to write audit/plans/<projeto>/PLAN-NNN.md for any new feature, application, backend, API or security audit, and PLAN-NNN-REMEDIATION.md from a REVIEW-NNN.json in remediation cycles. Produces requirements, architecture, data model, API contracts, threat model, test strategy, task dependency graph, agent/skill routing and acceptance criteria.
argument-hint: "[remediation REVIEW-NNN.json]"
model: claude-opus-5-5
effort: high
---

# ARES Plan

No application code changes happen before this plan is approved — **by the user** (`aprovo PLAN-NNN`) in manual mode,
or automatically on `submit-plan` when the user chose `modo automatico`.
Number plans sequentially per project (`ls audit/plans/<projeto>`). Write in Portuguese (code identifiers in English).

## Template — `audit/plans/<projeto>/PLAN-NNN.md`

```markdown
# PLAN-NNN — <título>
Run: <run_id> · Modo: develop|audit · Projeto: workspace/projetos/<slug> · Data: <ISO>

## 0. Perguntas em aberto e premissas
(o que foi assumido; o que muda o desenho se a resposta for diferente)

## 1. Requisitos
Funcionais (RF-01…) e não funcionais (RNF-01…: desempenho, disponibilidade, LGPD/privacidade, auditoria).

## 2. Análise do código existente
Stack, estrutura, dependências, testes existentes, autenticação atual, dívidas que afetam o plano. (Projeto novo: "n/a".)

## 3. Arquitetura
Camadas/módulos (routers → services → repositories → models), padrões (Clean/Hexagonal só se justificado), diagrama Mermaid.

## 4. Banco de dados
Tabelas, relações, constraints, índices, migrations (up/down), seed fictício.

## 5. Backend
Serviços, regras de negócio, tratamento de erros, configuração, logs/observabilidade.

## 6. API (contrato)
| Método | Rota | Auth | Autorização (objeto/função) | Request | Response | Erros | Idempotência/Paginação |

## 7. Autenticação e autorização
Fluxo de login/sessão/JWT (alg, expiração, refresh, revogação), papéis, matriz papel × ação, regra de ownership.

## 8. Segurança — threat model
Ativos, atores, fronteiras de confiança, pontos de entrada; ameaças STRIDE por fluxo; mapeamento OWASP API Top 10 / ASVS; controles planejados.

## 9. Estratégia de testes
Unitários, integração, API/contrato, banco, regressão, negativos, segurança (cross-user, mass assignment, injeção), desempenho (se aplicável). Comandos ARES que serão usados.

## 10. Skills e agentes
| Tarefa | Agente | Skills | Arquivos permitidos |

## 11. Tarefas e dependências
| ID | Tarefa | Agente | Depende de | Paralelizável? | Critério de aceite | Verificação (comando → evidência) |

```mermaid
graph TD
  T1[Modelagem do banco] --> T2[Repositories/serviços]
  T2 --> T3[Contrato da API]
  ...
```

## 12. Critérios de aceite globais
Build, testes verdes com evidência, SAST/deps triados, nenhum crítico/alto aberto não aceito, revisão final aprovada.

## 13. Riscos e rollback
Riscos técnicos/segurança, mitigação, como reverter.
```

## Remediation mode — `audit/plans/<projeto>/PLAN-NNN-REMEDIATION.md`
Input: latest `audit/findings/<projeto>/REVIEW-NNN.json`. Sections:
1. Achados a tratar (ID, severidade, confiança, local) — critical → high → medium; low/info opcional.
2. Por achado: causa raiz, correção proposta, variantes a procurar, **teste de regressão que falha antes da correção**, arquivos permitidos, agente (remediation-engineer), verificação.
3. Achados que exigem decisão humana (arquitetura, aceitar risco) — listar opções, sem decidir.
4. Ordem de execução e o que será re-testado/re-escaneado.

Register remediation plans with `python .claude/scripts/ares.py --project <projeto> submit-plan <path>` (no new user approval needed
unless the plan changes architecture, public API contracts or data model — then say so and wait).
