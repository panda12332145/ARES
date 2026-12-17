# ARES — Autonomous Engineering & Security Orchestration System

Camada de orquestração sobre o Claude Code que transforma uma sessão numa equipe de engenharia backend + AppSec
com etapas obrigatórias, aprovação humana, evidência real de ferramentas e ciclos de remediação com limite.

```
/ares Desenvolva um sistema de gerenciamento de usuários com FastAPI, PostgreSQL, JWT e painel administrativo.
```

## Como usar

1. Abra **esta pasta (`ARES`)** como pasta do projeto no Claude Code (app desktop → Code → abrir pasta, ou `claude` no terminal dentro dela).
   Na primeira vez, confie na pasta (os hooks e as permissões de `.claude/settings.json` só valem depois disso).
2. Modelo/esforço já vêm configurados: `claude-opus-5-5`, esforço `high` (`.claude/settings.json`).
   Para auditorias muito difíceis: `/effort max` na sessão.
3. Comandos:

| Comando | O que faz |
|---|---|
| `/ares <pedido>` | cria/altera software: plano → aprovação → implementação → testes → revisão de segurança → remediação → revisão final → relatório |
| `/ares-auditoria-codigo <projeto>` | auditoria de código (API, backend, frontend, banco, testes): bugs, lógica, dívidas, melhorias |
| `/ares-auditoria-visual <projeto>` | auditoria de UX/visual (frontend, QA, design, acessibilidade) |
| `/ares-auditoria-cybersec <projeto>` | auditoria de segurança Blue+Red: SAST/deps/OWASP/compliance **e** testes reais (nmap, ZAP, Burp) no servidor local |
| `/ares-auditoria-completa <projeto>` | todas as dimensões acima, usando dinamicamente toda a biblioteca de skills |

As auditorias não alteram o código do alvo, geram **dois .md** (`PLAN-<modo>-NNN.md` + `RESULT-<modo>-NNN.md`) e
**verificam cada achado 3×** (1 descobridor + 2 verificadores independentes; em cybersec os testes ativos também
rodam 3×). Os subagentes são dinâmicos, com modelo pela política do perfil (teto Opus 5.5/high, piso Sonnet 5.5/medium,
Haiku 5.5 só para rodar scripts).

### Modo automático ou manual (perguntado no início de cada execução)
Antes de mexer em qualquer projeto, o ARES pergunta como você quer seguir. Responda digitando, sozinho na mensagem:

| Frase | O que muda |
|---|---|
| `modo automatico` | o ARES faz tudo sem parar: aprova o plano sozinho, roda os testes ativos contra os alvos de `targets.yaml` sem pedir confirmação, instala pacotes e não mostra pedidos de permissão para ações dentro da pasta do ARES. Se depois de 5 ciclos sobrar crítico/alto, aceita como risco e lista no relatório final |
| `modo manual` | o fluxo de sempre: para no plano (`aprovo PLAN-NNN`), antes de testes ativos e nos bloqueios |

Pode trocar no meio da execução digitando a outra frase (trocar para automático aprova o plano pendente e resolve um bloqueio).
Nos dois modos continuam valendo os bloqueios de segurança (segredos, configuração protegida, skills ofensivas só em
cyber/completa, só alvos de `targets.yaml`), e `git push` e escrita fora da pasta do ARES sempre perguntam.

### Vários projetos ao mesmo tempo
Pode deixar várias conversas do Claude abertas na pasta `ARES`, cada uma num projeto de `workspace/projetos/`, todas
rodando juntas. Cada projeto tem a própria execução (`audit/runs/<projeto>/`), o próprio modo (automático/manual), os
próprios planos, achados e relatórios (`audit/{plans,findings,reports}/<projeto>/`). A única regra: **um projeto só
pode ter uma execução ativa** (para duas conversas não editarem os mesmos arquivos).

- Cada conversa fica ligada ao projeto em que está trabalhando. Uma conversa não edita o projeto de outra, não fica
  presa pela execução de outra e não herda o modo automático de outra.
- As frases abaixo valem para o projeto **da conversa em que você digita**. Para mandar em outro projeto, ponha o nome
  no fim: `aprovo PLAN-002 orbita-fiscal`, `modo automatico site-novo`, `pausar ares site-novo`, `abortar ares site-novo`.
- Ver tudo o que está rodando: `python .claude/scripts/ares.py status --all`.

O fluxo do `/ares`:

| Etapa | Quem | O que acontece |
|---|---|---|
| planning | planner + skill `ares-plan` | **pergunta o modo**; gera `audit/plans/<projeto>/PLAN-NNN.md` (13 seções, grafo de tarefas, agentes/skills, critérios de aceite) |
| awaiting_approval | **você** (manual) / automático | manual: lê o plano e digita `aprovo PLAN-NNN` (ou pede ajustes); automático: aprovado ao registrar |
| implementation | database / backend / api-architect / test / api-test | implementam conforme o plano |
| testing | scanner-runner | `run-tests.py` / `run-api-tests.py` → `audit/evidence/` |
| security_review | skill `ares-review` (8 verificações) | Semgrep + CodeQL, pip-audit + OSV, auditoria OWASP, pentest de API autorizado, `security_audit` → `audit/findings/<projeto>/REVIEW-NNN.json` |
| remediation ↺ | planner (modo remediação) + remediation-engineer | teste de regressão que falha → correção → re-teste → novo review (máx. 5 ciclos) |
| final_review | final-reviewer (independente) | `VERDICT: approved/rejected` |
| done | — | `audit/reports/<projeto>/FINAL-REPORT.md` |

### Frases que só você pode usar (digitadas no chat)
| Frase | Efeito |
|---|---|
| `modo automatico` / `modo manual` | escolhe (ou troca) como a execução segue |
| `aprovo PLAN-001` | aprova o plano pendente e libera a implementação |
| `aceito risco ARES-SEC-003 <motivo>` | aceita formalmente um achado (fica registrado no relatório) |
| `desbloquear ares +2` | libera 2 ciclos extras quando o limite de 5 foi atingido |
| `pausar ares` / `retomar ares` | pausa (Claude pode parar e não altera código) / retoma |
| `abortar ares` | encerra a execução |

O Claude **não consegue** fazer nada disso sozinho: o hook `PreToolUse` bloqueia os comandos equivalentes e qualquer escrita em `audit/runs/` e `audit/sessions/`.
No terminal você também pode usar `python .claude/scripts/ares.py --project <projeto> approve PLAN-001`, `ares.py --project <projeto> set-mode auto|manual` etc.

## O que está instalado

### Biblioteca de skills (`.claude/skills-library/`, ~500 skills)
Importadas do [davila7/claude-code-templates](https://github.com/davila7/claude-code-templates) e organizadas por
categoria: `cybersecurity/{offensive,defensive,appsec,compliance-grc}`, `development/{backend,frontend,api,database,
devops-infra,testing-qa,git,languages-arch,ai-dev,workflow-automation,outros}`, `documents/`, `data/`. **Não são
auto-carregadas** (seriam contexto demais): o catálogo `manifests/skills-catalog.json` (com sha256 por arquivo) é
consultado por `build-catalog.py query` e o orquestrador injeta só as skills escolhidas em cada subagente. As skills
**ofensivas** só são liberadas no modo `audit-cybersec`/`audit-full`, contra alvo de `targets.yaml` (o hook bloqueia o
resto). Integridade conferida a cada sessão (`build-catalog.py check`). Ficaram de fora marketing, criativo, científico,
consumo e as cópias proprietárias de documentos da Anthropic; roteiro de auditoria em `manifests/audit-profiles.json`.

### 25 skills de terceiros no núcleo (fixadas por commit, sem alterações)
| Grupo | Skills | Origem (licença) |
|---|---|---|
| Backend | fastapi-templates, async-python-patterns, python-testing-patterns, architecture-patterns | wshobson/agents `34e50fe` (MIT) |
| Backend / qualidade | api-and-interface-design, test-driven-development, debugging-and-error-recovery, code-review-and-quality, security-and-hardening | addyosmani/agent-skills `e997ac5` (MIT) |
| QA | api-testing, contract-testing, database-testing, performance-testing, security-testing | petrkindlmann/qa-skills `5087a34` (MIT) |
| AppSec | owasp-api, owasp-web | markusweldon/claude-owasp-security-skills `4af4f28` (MIT) |
| AppSec / auditoria | testing-apis, auditing-code-for-vulnerabilities, reviewing-code-changes, auditing-supply-chain | trilwu/secskills `ca53957` (MIT) |
| SAST / supply chain | semgrep, codeql, sarif-parsing, supply-chain-risk-auditor | trailofbits/skills `149d7b2` (CC BY-SA 4.0) |
| **Metodologia de auditoria (obrigatória)** | security-audit | cloudflare/security-audit-skill `c1c8a8c` (MIT) |

**`security-audit` é obrigatória em toda análise de segurança** (dentro ou fora do `/ares`): está pré-carregada em
security-auditor, vulnerability-researcher, api-pentester e final-reviewer; o hook `user-prompt-submit.py` lembra o
Claude dela em todo pedido de segurança; o `ares-review` tem a etapa obrigatória `security_audit`; e o
`validate-findings.py` recusa review sem essa etapa executada ou com achado `ARES-SEC` confirmado sem `trust_boundary`.
Modo padrão: guidance (aplica os princípios). Peça "auditoria completa" para rodar as 6 fases da Cloudflare
(saída em `audit/evidence/security-audit/`, validada via Node com `.claude/scripts/security-audit-validate.cjs`).
No Windows, os validadores originais da Cloudflare se recusam a rodar (exigem `O_NOFOLLOW`, que o Windows não tem);
esse adaptador reaproveita a lógica de validação deles sem alterá-la e troca só a leitura do arquivo por uma
verificação equivalente (sem symlink, arquivo regular, limite de 5 MiB, UTF-8 estrito). A regra deles de só executar
código do alvo em sandbox do sistema operacional continua valendo: sem ela, a pista fica `unverified`.

Cada pasta tem `SOURCE.md` (repo, commit, caminho) e `LICENSE.upstream`. Os hashes SHA-256 de todos os arquivos estão em
`manifests/skills-lock.yaml`; o hook `skill-integrity.py` confere a cada sessão e avisa se algo mudou.
Conferência manual: `python .claude/hooks/skill-integrity.py --check`.

### 3 skills próprias
`/ares` (orquestrador, só por comando seu) · `ares-plan` (modelo de plano) · `ares-review` (revisão em 8 etapas, incluindo `security_audit`).
Os nomes evitam `/plan` e `/review`, que colidem com comandos nativos.

### 12 agentes (`.claude/agents/`)
planner · backend-engineer · api-architect · database-engineer · test-engineer · api-test-engineer ·
security-auditor · vulnerability-researcher · scanner-runner · api-pentester · remediation-engineer · final-reviewer.
Modelo e esforço por agente (teto Opus 5.5 `high`, piso Haiku 5.5, Sonnet 5.5 entre `medium` e `high`):

| Modelo / esforço | Agentes | Por quê |
|---|---|---|
| Opus 5.5 · high | planner, security-auditor, vulnerability-researcher, final-reviewer | raciocínio difícil cujo erro se propaga (plano, auditoria, taint/variantes, veredito) |
| Sonnet 5.5 · high | api-architect, remediation-engineer, api-pentester | julgamento de design/segurança durante a execução |
| Sonnet 5.5 · medium | backend-engineer, database-engineer, test-engineer, api-test-engineer | implementação guiada por plano detalhado; a Anthropic recomenda começar o Sonnet 5.5 em `medium` para código agêntico |
| Haiku 5.5 · medium | scanner-runner | só roda scripts e relata a saída, sem skills pré-carregadas (a Anthropic recomenda começar o Haiku em `medium`; em `low` ele pode pular verificações) |

O orquestrador (sessão principal) continua em Opus 5.5 / `high`. Preço por 1M tokens (entrada/saída): Opus 5.5 $4/$20,
Sonnet 5.5 $2/$10, Haiku 5.5 $0,10/$0,50. A política é verificada por `tests/test_config.py`.
Auditores e revisores **não alteram código** (hook por agente só deixa escrever em `audit/findings` ou `audit/reports`);
o scanner-runner só roda `.claude/scripts/run-*.py`; o api-pentester só acessa hosts de `manifests/targets.yaml`.
Mapa tarefa → agente → skills: `manifests/routing.yaml` e `manifests/agents-registry.yaml`.

### Ferramentas (fora do OneDrive, em `%USERPROFILE%\.ares\tools`)
| Ferramenta | Versão | Verificação |
|---|---|---|
| Semgrep (venv Python) | 1.186.0 | PyPI |
| pip-audit, pytest (+xdist, cov, asyncio), httpx, hypothesis, jsonschema, PyYAML | ver `requirements.txt` | PyPI |
| OSV-Scanner | 2.7.1 | SHA-256 conferido com `SHA256SUMS` oficial |
| CodeQL bundle | 2.27.6 | SHA-256 conferido com `checksum.txt` oficial |
| OWASP ZAP (pacote Crossplatform) | 2.17.0 | SHA-256 conferido com o publicado na release oficial; roda com o JDK 17 detectado (`C:\Program Files\Java\jdk-17`), sem mexer no `java` do PATH (que continua sendo o Java 8) |

Caminhos em `manifests/tools-registry.yaml`. Reinstalar/atualizar: `powershell -ExecutionPolicy Bypass -File .\install-tools.ps1 [-Force]`.
Não use `%LOCALAPPDATA%`: dentro do app Claude o Windows redireciona essa pasta para o armazenamento do app.

## Scripts (`.claude/scripts/`)
| Script | Faz | Paralelismo |
|---|---|---|
| `ares.py` | máquina de estados (`status`, `init --mode develop\|audit-*`, `submit-plan`, `advance`, `record-tests`, `record-review`, `record-final`) | — |
| `build-catalog.py build\|check\|query\|show` | indexa/confere a biblioteca de skills e seleciona skills por perfil/categoria/tag (`skills-catalog.json`) | — |
| `run-sast.py --target <p>` | Semgrep + CodeQL ao mesmo tempo, SARIF mesclado (merge da Trail of Bits), resumo | Semgrep `--jobs`=núcleos, CodeQL `--threads` + ~60% RAM, jobs simultâneos |
| `run-deps.py --target <p>` | pip-audit (`--no-deps --disable-pip`) + OSV-Scanner | simultâneos |
| `run-tests.py --target <p>` | pytest com junit/cobertura (ou `npm test`) | `pytest -n auto` |
| `run-api-tests.py --target <p>` | testes de API (pytest `tests/api` ou Playwright) | idem |
| `run-dast.py --url <alvo> [--openapi <spec>] [--active]` | ZAP via Automation Framework em modo `-silent`: spider + scan passivo (padrão) ou + scan **ativo** (`--active`, só com sua aprovação); relatórios JSON/HTML | ZAP com ~25% da RAM |
| `run-nmap.py --target <host> [--ports] [--profile quick\|default\|service\|vuln] [--active]` | varredura de portas/serviços só contra `targets.yaml`; `vuln` exige `--active` | — |
| `validate-findings.py <review>` | valida o REVIEW contra o schema e regras de rastreabilidade | — |
| `generate-report.py --project <projeto> [--kind final\|result]` | `FINAL-REPORT.md` (develop) ou `RESULT-<modo>-NNN.md` (auditoria) a partir das evidências reais, confinado a `audit/reports/` | — |

Bancos do CodeQL ficam em `%USERPROFILE%\.ares\work\codeql-db` (fora do OneDrive).

## Hooks (`.claude/hooks/`)
| Evento | Script | Faz |
|---|---|---|
| SessionStart | `skill-integrity.py` | confere o núcleo × lock **e a biblioteca × catálogo**, ferramentas, mostra o status |
| UserPromptSubmit | `user-prompt-submit.py` | aplica suas frases (cada uma sozinha, numa linha) e injeta o status |
| PreToolUse (`.*`) | `pre-tool-check.py` | roda para TODAS as ferramentas: bloqueia edição em `workspace/projetos` sem plano aprovado, protege config/estado/manifests/biblioteca, trava o plano aprovado, nega leitura de segredos (path e glob), **trava as skills ofensivas fora de audit-cybersec/full**, nega comandos privilegiados (inclusive ofuscados, `python -c`, `claude -p`), normaliza UNC/`\\?\`; pede confirmação para `git push` |
| PostToolUse / SubagentStop (`.*`) | `audit-log.py` | trilha em `audit/history/AAAA-MM-DD.jsonl` (UTC) com redação de segredos eficaz |
| Stop | `stop-validation.py` | impede encerrar com etapa ativa pendente (máx. 6 vezes seguidas por etapa) |
| (por agente) | `agent-guard.py` | restringe escrita/shell/alvos de cada agente |

Todos os hooks são chamados por `.claude/hooks/_launcher.py` (bootstrap que resolve `CLAUDE_PROJECT_DIR` dentro do
Python — funciona em bash, PowerShell e cmd — e **falha fechado**: em qualquer erro, a ferramenta é bloqueada e o erro
vai para `audit/history/hook-errors.log`). Manutenção do próprio ARES (editar skills, hooks, settings): inicie o Claude
com a variável `ARES_MAINTENANCE=1`.

## Estrutura
```
ARES/
├─ CLAUDE.md  README.md  requirements.txt  install-tools.ps1  pytest.ini
├─ .claude/  settings.json  agents/ (12)  skills/ (32: 3 próprias + 4 de auditoria + 25 núcleo)  skills-library/ (~500)  hooks/  scripts/
├─ manifests/  skills-lock.yaml  skills-catalog.json  audit-profiles.json  agents-registry.yaml  routing.yaml  targets.yaml  tools-registry.yaml
├─ tests/  (suíte do controlador, hooks e configuração)
├─ workspace/projetos/   ← seus projetos (cada um com seu próprio git)
└─ audit/  plans/  findings/  evidence/{sast,deps,dast,pytest,api-tests}/  reports/  remediation/  history/
```

## Verificação feita na instalação
- `pytest` deste repositório: controlador, hooks (com o JSON real dos eventos) e configuração (frontmatter dos agentes/skills, lock, settings).
- Testes originais da Trail of Bits (`merge_sarif`, `sarif_helpers`): passam, exceto 4 que exigem `jq` (não instalado).
- Smoke test real num app FastAPI propositalmente vulnerável: CodeQL detectou `py/sql-injection` e `py/command-line-injection`;
  Semgrep detectou `subprocess-shell-true` (o Semgrep OSS **não** pegou a SQL injection via f-string — por isso os dois rodam juntos);
  pip-audit e OSV acharam 10 CVEs no `requests==2.19.0` pinado; pytest paralelo rodou e comprovou a injeção.
- DAST real com ZAP contra um servidor local propositalmente inseguro (127.0.0.1): o baseline passivo achou 6 alertas
  (CSP e anti-clickjacking ausentes, cookie sem HttpOnly/SameSite, versão no header `Server`, falta de nosniff); o scan
  ativo achou também o **XSS refletido** (alto, CWE-79).
- Fluxo ponta a ponta do `ares.py` + hooks numa raiz temporária (bloqueio antes do plano → aprovação do usuário → testes → SAST → review → remediação → relatório).

## Limites conhecidos
- Os hooks são uma barreira forte, não absoluta: um comando ofuscado num shell ainda poderia contornar a checagem de texto. A trilha em `audit/history` registra tudo.
- DAST só alcança o que o spider encontra: para APIs, passe `--openapi` com a especificação; endpoints autenticados exigem configurar autenticação no plano do ZAP.
- O `api-pentester` valida URLs que aparecem no comando; requisições montadas dentro de scripts Python não passam por essa checagem — mantenha `targets.yaml` restrito.
- Nada aqui prova ausência de vulnerabilidades: o relatório diz o que foi executado, o que não foi e o que precisa de verificação manual.
- Testes ativos só em sistemas seus ou com autorização por escrito, de preferência em homologação com dados descartáveis.

## 📊 Métricas

<!-- metrics:start -->
| Métrica | Valor |
|---|---|
| ⭐ Stars | 0 |
| 🍴 Forks | 0 |
| 📌 Issues abertas | 0 |
| 🕐 Último commit | 2026-12-03 |
<!-- metrics:end -->
