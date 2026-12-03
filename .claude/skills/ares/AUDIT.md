# ARES — procedimento comum das auditorias (code / visual / cybersec / full)

Isto é o passo a passo compartilhado pelas skills `ares-auditoria-*`. A skill que te trouxe aqui define o **modo**
(`audit-code | audit-visual | audit-cybersec | audit-full`) e o **perfil** em `manifests/audit-profiles.json`.
Você é o orquestrador (Opus 5.5 / high): você coordena; subagentes dinâmicos fazem o trabalho. Os hooks impõem as regras.

**Vários projetos ao mesmo tempo:** cada conversa trabalha num projeto e cada projeto tem a sua execução. `<projeto>` é o
nome da pasta em `workspace/projetos/`; **todo** comando do `ares.py`/`generate-report.py` leva `--project <projeto>`, e
planos/achados/relatórios ficam em `audit/{plans,findings,reports}/<projeto>/` (ver `.claude/skills/ares/SKILL.md`).

## 0. Início (etapa: planning)
1. `python .claude/scripts/ares.py --project <projeto> status`. Se já há run ativo DESTE projeto, retome-o (não inicie outro). Runs de outros projetos são de outras conversas.
2. Alvo: um projeto em `workspace/projetos/<slug>`. Se o usuário deu um caminho, use-o; senão, pergunte qual projeto.
   Auditoria **não altera o código do alvo** — é só leitura e testes com evidência.
3. `python .claude/scripts/ares.py init "<pedido resumido>" --mode <modo> --project workspace/projetos/<slug>`.
4. **Pergunte o modo de aprovação e PARE** (igual ao passo 0.4 de `.claude/skills/ares/SKILL.md`): o usuário digita
   `modo automatico` (o ARES aprova o plano sozinho e roda os testes ativos autorizados sem perguntar) ou
   `modo manual` (para no plano, antes dos testes ativos e nos bloqueios). Sem isso o `submit-plan` é recusado.

## 1. Plano (etapa: planning → awaiting_approval)
- Delegue ao agente **planner** (skill `ares-plan`) a escrita de `audit/plans/<projeto>/PLAN-<modo>-NNN.md`. O plano traz: escopo e
  fronteiras de confiança, as **dimensões do perfil**, as **skills escolhidas por dimensão** (do catálogo), os modelos
  por subagente, os critérios de aceite, e — em cyber — os alvos autorizados e o plano dos testes ativos.
- Monte a seleção de skills por dimensão:
  `python .claude/scripts/build-catalog.py query --profile <modo> --dimension <nome> --json`
  (em cyber/full, acrescente `--allow-offensive` só na dimensão ofensiva). Nunca injete o catálogo inteiro num contexto:
  por dimensão, leia só os SKILL.md selecionados e passe o essencial ao subagente.
- Registre: `python .claude/scripts/ares.py --project <projeto> submit-plan audit/plans/<projeto>/PLAN-<modo>-NNN.md`.
- **Manual:** apresente o resumo do plano e **PARE**: *para aprovar, digite `aprovo PLAN-NNN`* (ou peça ajustes).
  Você não aprova. **Automático:** o `submit-plan` já aprovou; mostre um resumo curto e siga direto para a execução.

## 2. Execução (etapa: implementation — após o "aprovo")
A auditoria não implementa nada; "implementation" aqui é a fase de coleta/análise. Depois vá para `testing`.
- **Subagentes dinâmicos, por dimensão.** Para cada dimensão do perfil, crie um subagente **somente-leitura** com as
  skills que o catálogo devolveu. Escolha modelo/esforço pela `model_policy` do perfil (role de cada dimensão):
  teto **claude-opus-5-5/high** (consolidação, triagem de segurança, veredito), **claude-sonnet-5-5** (high para
  julgamento de design/segurança; medium para execução guiada), **claude-haiku-5-5** só para rodar scripts. Nunca
  passe do teto nem desça do piso definido no perfil.
- **Paralelize** dimensões independentes somente-leitura; a consolidação espera todas. Verifique cada relatório contra
  o repositório (não confie só no texto do subagente).
- **Ferramentas reais** (quando o perfil pede): `run-sast.py`, `run-deps.py`, `run-tests.py`, `run-api-tests.py`,
  `run-dast.py`, `run-nmap.py` — delegue ao **scanner-runner** (Haiku) e ao **api-pentester** (cyber). Evidência em
  `audit/evidence/`. Testes ativos só em `manifests/targets.yaml` (nos dois modos). No **manual**, peça confirmação
  antes deles e antes de `--active`; no **automático**, o usuário já autorizou — rode e registre a evidência.
- Ao fim da coleta: `python .claude/scripts/ares.py --project <projeto> advance --to testing`.

## 3. Verificação tripla (3×) — o coração da credibilidade
Todo achado passa por **3 verificações independentes**: 1 descobridor + **2 verificadores** em instâncias frescas,
adversariais (cada verificador tenta DERRUBAR o achado, sem saber que o anterior confirmou). Só vira `confirmed` o que
sobrevive às 3; o que cair vira `needs-validation`/`false_positive` com o motivo. Em `audit-cybersec`, os **testes
ativos também rodam 3 vezes** e só conta o que reproduz nas 3. `verification_passes` está no estado (= 3).
- Rode os testes do alvo e registre: `ares.py --project <projeto> record-tests --result passed|failed --evidence <dir>` (a evidência
  precisa ser um diretório real de `audit/evidence/{pytest,api-tests}` com `summary.json` coerente).

## 4. Revisão de segurança (etapa: security_review)
- Rode a skill `ares-review` (as 8 verificações, incluindo a `security_audit` obrigatória). Produza
  `audit/findings/<projeto>/REVIEW-NNN.json` e valide com `validate-findings.py`.
- `python .claude/scripts/ares.py --project <projeto> record-review audit/findings/<projeto>/REVIEW-NNN.json`
  → sem crítico/alto aberto: vai para `final_review`; senão entra em remediação (mas **auditoria não corrige código**:
  liste as correções recomendadas e, se o usuário quiser que o ARES corrija, isso é um run `develop` à parte).

## 5. Revisão final e os 2 .md (etapa: final_review → done)
- Delegue ao **final-reviewer** (independente). `ares.py --project <projeto> record-final --verdict approved|rejected --report <arquivo>`.
- Gere o **resultado**: `python .claude/scripts/generate-report.py --project <projeto> --kind result` →
  `audit/reports/<projeto>/RESULT-<modo>-NNN.md`. Complete-o com a curadoria: achados confirmados 3× por severidade/impacto,
  local, evidência (caminho real) e a recomendação/menor correção; depois a lista do que **não** foi coberto.
- Entregue ao usuário os **dois arquivos**: `PLAN-<modo>-NNN.md` e `RESULT-<modo>-NNN.md`.

## Inegociáveis
- Nunca invente saída de ferramenta, resultado de teste ou exploração. Todo "confirmado"/"passou" tem caminho de evidência.
- Skills ofensivas só em `audit-cybersec`/`audit-full` e contra `targets.yaml` (o hook bloqueia o resto).
- A mensagem final separa: **coberto · confirmado (3×) · não confirmado · não coberto · requer verificação manual**.
