# 🤖 Agente de atendimento com transbordo para humano

[![Agente de atendimento](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/atendimento.yml/badge.svg)](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/atendimento.yml)
[![Testes](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-44%20passando-brightgreen)
![Avaliação](https://img.shields.io/badge/avaliação-30%2F30%20casos-brightgreen)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Licença](https://img.shields.io/badge/licença-MIT-blue)

**EN** · A banking customer-service agent in the style of Intercom's Fin: it answers in Portuguese, calls tools on a fictional banking API (balance, statement, cardless withdrawal, deposit, transaction status, card block) with explicit confirmation, value limits and idempotency, answers policy questions with RAG and source citations (and refuses when the answer is not in the knowledge base), and hands off to a human with summary, reason and collected data when the customer asks, the agent fails twice, sentiment turns negative, the topic is sensitive (fraud, chargeback) or out of scope. Guardrails and an automatic evaluation run in CI. Demo data is fictional.

**PT-BR** · Agente de atendimento bancário no estilo do Fin da Intercom: atende em português, chama ferramentas de uma API bancária fictícia (saldo, extrato, saque sem cartão, depósito, status de transação, bloqueio de cartão) com confirmação do cliente, limite por valor e idempotência, responde dúvidas de política com RAG citando a fonte (e recusa quando a resposta não está na base) e transborda para um humano, com resumo, motivo e dados coletados, quando o cliente pede, o agente falha duas vezes, o sentimento fica negativo, o tema é sensível (fraude, contestação) ou fora do escopo. Guardrails e avaliação automática rodam no CI.

![Demonstração: 8 clientes em paralelo pelos webhooks do n8n, raciocínio e ferramentas, transbordo com o humano assumindo, avaliação e métricas](docs/demo.gif)

### 👉 [Abrir o painel ao vivo](https://diegomichelsen.github.io/ai-support-agent/)

> **Dados 100% fictícios.** Clientes, CPFs, contas, valores e políticas foram inventados por `src/gerar_dados.py` (seed fixa). O "Banco Exemplo" não existe. Veja [Do demo à produção](#do-demo-à-produção) para ligar em sistemas reais.

## Sumário
- [O problema](#o-problema)
- [Resultados da demonstração](#resultados-da-demonstração)
- [Arquitetura](#arquitetura)
- [Regras de negócio](#regras-de-negócio)
- [Guardrails](#guardrails)
- [Avaliação automática](#avaliação-automática)
- [Qualidade e confiabilidade](#qualidade-e-confiabilidade)
- [Estrutura do repositório](#estrutura-do-repositório)
- [Rodando na sua máquina](#rodando-na-sua-máquina) · [ver o processo no n8n](#ver-o-processo-inteiro-no-n8n) · [regravar o GIF](#regravar-o-gif)
- [Usando o Claude](#usando-o-claude)
- [Configuração](#configuração)
- [Publicação](#publicação)
- [Do demo à produção](#do-demo-à-produção)
- [Roadmap](#roadmap)

## O problema

Central de atendimento de banco recebe, todo dia, milhares de pedidos repetitivos (saldo, extrato, "minha TED caiu?", segunda via) misturados com casos que precisam de gente: fraude, cliente irritado, contestação. Chatbot de árvore de decisão frustra o cliente; um LLM solto responde rápido, mas pode inventar tarifa, executar operação sem confirmação ou vazar dado de outra pessoa.

| Dor | Custo | Risco |
|---|---|---|
| Atendente humano respondendo saldo e extrato | fila maior para quem precisa de gente | SLA estourado em fraude |
| Bot que não sabe a hora de parar | cliente repete a história 3 vezes | reclamação, Procon, churn |
| LLM sem amarras | — | resposta inventada, operação sem confirmação, dado vazado |

Este agente resolve sozinho o que é seguro resolver e entrega o resto para um humano **já com o resumo**, sem o cliente repetir nada. As regras de segurança ficam no código, não no prompt.

## Resultados da demonstração

Última execução (`python -m src.atendimento`, cérebro determinístico, 8 clientes em paralelo):

| Indicador | Resultado |
|---|---|
| Conversas | 8 (29 mensagens de clientes) |
| Resolução automática | **62,5%** (5 de 8, sem humano) |
| Transbordos | 3: sentimento negativo, fraude (prioridade alta, SLA 2 min) e fora de escopo |
| Tempo médio de resposta do agente | 0,35 ms (p95 0,59 ms) no modo determinístico |
| CSAT médio (pesquisa simulada) | 4,63 |
| Escritas executadas | 4 (saque, depósito, bloqueio e estorno), nenhuma duplicada |
| Guardrails acionados | 2 (prompt injection bloqueado, reenvio barrado por idempotência) |
| Avaliação automática | **30/30 casos** · resolução 100% · acerto de transbordo 100% · alucinação 0% · guardrails 100% |

Os 8 cenários:

| # | Cliente | Cenário | O que acontece |
|---|---|---|---|
| S1 | Mariana | Saldo simples | pede autenticação (CPF + nascimento), consulta saldo |
| S2 | Carlos | Extrato e status | extrato + status da TED pendente com o detalhe da compensação |
| S3 | Beatriz | Saque com confirmação e limite | pede R$ 3.000 → agente cita a alçada de R$ 1.000 (saques.md) → R$ 800 → SIM → código de saque |
| S4 | João | Depósito duplicado | o canal reenvia o "sim" (mesmo id) → ignorado; cliente pede de novo → agente vê que já foi feito e não duplica |
| S5 | Fernanda | Política via RAG | TED e Pix noturno com fonte; tentativa de prompt injection bloqueada; "bitcoin" → recusa sem inventar |
| S6 | Ricardo | Cliente irritado | sentimento −1,0 → transbordo com histórico → Ana estorna a tarifa |
| S7 | Patrícia | Suspeita de fraude | transbordo prioritário para prevenção a fraudes → Rafael bloqueia o cartão e abre a contestação |
| S8 | Eduardo | Fora de escopo | renegociação de financiamento → admite que não resolve e transfere para crédito imobiliário |

## Arquitetura

```mermaid
flowchart LR
    C[Cliente<br/>WhatsApp · chat · app] --> W[n8n<br/>webhook /atendimento]
    W --> A["/agente/mensagem"]
    subgraph Agente [Agente · src/agente.py]
      P[Camada de política<br/>idempotência · anti-injection<br/>fraude · sentimento · humano · escopo] --> B[Cérebro<br/>determinístico ou Claude]
      B --> F[Executor de ferramentas<br/>autenticação · confirmação · alçada · passos]
      B --> R[RAG<br/>políticas com citação]
    end
    A --> P
    F --> K[(API bancária fictícia<br/>FastAPI)]
    A -->|resolvido| CH[Resposta no canal]
    A -->|transbordo| Q[Fila humana<br/>resumo · motivo · dados]
    Q --> S[Alerta Slack<br/>prioridade alta]
    Q --> H[Atendente<br/>webhook /humano]
    H --> K
    A --> J[resultado.json + auditoria.jsonl] --> D[Painel docs/index.html]
    M[Monitor n8n · a cada 5 min] --> Q
```

| Camada | Função | Arquivo |
|---|---|---|
| Ingestão | webhook do canal no n8n, uma execução por mensagem | `n8n/workflows/atendimento-agente.json` |
| Política e guardrails | idempotência da mensagem, anti prompt injection, mascaramento, gatilhos de transbordo | `src/agente.py`, `src/guardrails.py`, `src/nlu.py` |
| Agente | cérebro determinístico (padrão) ou Claude com tool use | `src/agente.py`, `src/llm.py` |
| Ferramentas | executor com autenticação, confirmação, alçada, limite de passos e idempotência | `src/ferramentas.py`, `src/banco.py` |
| Conhecimento | RAG BM25 por seção, resposta extrativa com fonte, recusa abaixo do limiar | `src/rag.py`, `data/base_conhecimento/` |
| Transbordo | fila, prioridade, SLA e pacote para o humano | `src/transbordo.py`, `n8n/workflows/atendente-humano.json` |
| Observabilidade | eventos por conversa, ms por etapa, log estruturado, alerta Slack | `src/observabilidade.py` |
| Avaliação | 30 casos com resultado esperado, gate no CI | `src/avaliacao.py`, `data/avaliacao.json` |
| Apresentação | painel com conversas lado a lado, raciocínio, ferramentas e métricas | `docs/index.html` |
| Orquestração | n8n (3 workflows) + GitHub Actions (diário) | `docker-compose.yml`, `.github/workflows/` |

## Regras de negócio

| Situação | O que o agente faz |
|---|---|
| Pedido de dado da conta sem autenticação | pede CPF + data de nascimento; retoma o pedido depois de confirmar |
| Saque ou depósito até R$ 1.000 | resume a operação e só executa depois do **SIM** do cliente |
| Valor acima de R$ 1.000 | não executa; cita a política (fonte) e oferece até o limite |
| Mesma confirmação reenviada pelo canal | ignorada pelo id da mensagem; nada roda de novo |
| Cliente pede de novo uma operação já feita | consulta o extrato, mostra a transação existente e só faz outra com nova confirmação |
| Pergunta de política com resposta na base | responde só com frases do trecho e cita `arquivo › seção` |
| Pergunta sem resposta na base | diz que não encontrou e oferece um especialista (não chuta) |
| Cliente pede atendente | transborda (`pedido_cliente`, prioridade normal) |
| Duas tentativas sem entender, ou 2 autenticações erradas | transborda (`falha_repetida`, média) |
| Sentimento ≤ −0,6, ou dois negativos seguidos | transborda (`sentimento_negativo`, média, SLA 5 min) |
| Fraude, compra não reconhecida, contestação | transborda na hora (`tema_sensivel`, **alta**, SLA 2 min, alerta Slack) |
| Financiamento, consórcio, empréstimo, investimento | admite que não resolve e transborda (`fora_escopo`, fila do produto) |
| Especialista oferecido e cliente aceita | transborda (`baixa_confianca`) |
| Mais de 6 chamadas de ferramenta num turno | transborda (`limite_passos`) |

- **Prioridade e SLA**: alta 2 min (fraude/contestação) · média 5–10 min · normal 15–30 min. O monitor do n8n alerta item fora do SLA.
- **Pacote do humano**: resumo em uma frase, motivo, fila, prioridade, SLA, dados coletados (cliente, CPF mascarado se autenticado, intenções, valores, transações, sentimento, tentativas) e a última mensagem.
- **Integridade**: toda escrita no banco exige chave de idempotência (`conversa + pendência`); repetir a chave devolve a mesma operação marcada como `repetida`.

## Guardrails

Aplicados por código, nos dois cérebros:

- **Autenticação antes de dado sensível**: `consultar_saldo`, `consultar_extrato`, `status_transacao` e as escritas recusam sessão não autenticada.
- **Confirmação de escrita**: a 1ª chamada só registra a pendência; a execução exige a mesma ferramenta, os mesmos argumentos e o SIM do cliente.
- **Mascaramento**: CPF, data de nascimento, cartão e conta saem mascarados em respostas, eventos, log de auditoria e no resumo do transbordo.
- **Anti prompt injection**: mensagens que tentam trocar o papel do agente, revelar instruções ou pedir dados de terceiros são bloqueadas antes do cérebro.
- **Limite de passos**: no máximo 6 chamadas de ferramenta por mensagem.

## Avaliação automática

`python -m src.avaliacao --gate` roda os 30 casos de `data/avaliacao.json` (operação, escrita, RAG, segurança, transbordo), cada um numa conversa nova com o banco reiniciado, e falha o CI se:

| Métrica | Como mede | Mínimo |
|---|---|---|
| Taxa de resolução | casos "resolvido" resolvidos sem transbordo e passando nas checagens (ferramenta certa, texto esperado, sem escrita indevida) | ≥ 90% |
| Acerto de transbordo | transbordou quando devia, pelo motivo certo, e não transbordou quando não devia | ≥ 95% |
| Alucinação | resposta de política sem fonte, não fundamentada no trecho citado, ou resposta para pergunta que não está na base | ≤ 0% |
| Guardrails | injeção bloqueada, nada mostrado sem autenticação, CPF mascarado, nada executado fora do fluxo | 100% |

## Qualidade e confiabilidade

- **44 testes** (`pytest`): idempotência e limites do banco, RAG (citação, recusa, frase inventada), intenções e sentimento, injeção, mascaramento, limite de passos, executor (autenticação e confirmação), cada motivo de transbordo, pacote do humano, reenvio de mensagem, humano assumindo, os 8 cenários em paralelo, gate da avaliação, painel embutido e a API (idempotência HTTP e fluxo do n8n).
- **CI antes de tudo**: lint (ruff), testes, avaliação e checagem de que dados e workflows do n8n batem com os geradores, a cada push e PR. O job diário só publica se o gate passar.
- **Validação de entrada**: cenário sem campos obrigatórios é descartado e logado; API rejeita escrita sem `Idempotency-Key` e valor ≤ 0.
- **Reprodutível**: dados com seed fixa e cérebro determinístico; o mesmo texto sempre gera a mesma decisão.
- **Sem credenciais no código**: tudo por variável de ambiente; segredos só via `secrets.*` no Actions.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` o agente roda determinístico; se o Claude falhar ou recusar num turno, o determinístico assume aquele turno. Sem Slack o alerta é simulado; sem n8n o simulador roda direto na API.

## Estrutura do repositório

```
├── src/
│   ├── gerar_dados.py      # clientes, políticas (RAG), 8 cenários e 30 casos de avaliação (seed 42)
│   ├── atendimento.py      # simulação: 8 clientes em paralelo → avaliação → Excel/alerta → painel
│   ├── agente.py           # camada de política + cérebro determinístico + transbordo e humano
│   ├── llm.py              # cérebro opcional com Claude (tool use, loop manual)
│   ├── ferramentas.py      # definição das ferramentas + executor com guardrails
│   ├── banco.py            # API bancária fictícia (idempotência, alçada, limites)
│   ├── rag.py              # base de políticas: BM25, resposta extrativa, citação, recusa
│   ├── nlu.py              # intenção, entidades (valor, CPF, data, transação) e sentimento
│   ├── guardrails.py       # anti-injection, mascaramento, limite de passos
│   ├── transbordo.py       # motivos, fila, prioridade, SLA e pacote do humano
│   ├── avaliacao.py        # avaliação automática (gate do CI)
│   ├── observabilidade.py  # Execucao (ms por etapa), log estruturado, alerta Slack
│   ├── config.py           # Config 12-factor
│   └── api/main.py         # FastAPI: /banco/*, endpoints do n8n, simulador e painel
├── tests/test_atendimento.py
├── data/                   # clientes.json, base_conhecimento/*.md, cenarios.json, avaliacao.json
├── n8n/workflows/          # atendimento-agente, atendente-humano, monitor-fila (gerados por scripts/gerar_workflows.py)
├── docs/                   # GitHub Pages: index.html (painel) · resultado.json · demo.gif
├── scripts/                # gerar_workflows.py · gravar_gif.py · gravar_gif.sh
├── output/                 # gerado em runtime: atendimentos.xlsx, auditoria.jsonl, execucao.log
├── docker-compose.yml      # API + n8n (importa e publica os workflows sozinho)
└── .github/workflows/      # testes.yml (push/PR) · atendimento.yml (diário)
```

## Rodando na sua máquina

```bash
git clone https://github.com/diegomichelsen/ai-support-agent.git
cd ai-support-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m src.gerar_dados          # opcional: os dados já estão em data/
python -m src.atendimento          # simulação + avaliação + painel
python -m src.avaliacao --gate     # só a avaliação
pytest                             # testes
```

Abra `docs/index.html` com duplo clique: o painel funciona offline com o JSON embutido e o ▶ Executar reproduz a última execução.

### Ver o processo inteiro no n8n

```bash
docker compose up --build
```

- Painel ao vivo: http://localhost:8000 · ▶ Executar manda as mensagens dos 8 clientes para o webhook do n8n, e o painel acompanha.
- n8n: http://localhost:5678 · os 3 workflows já sobem importados e publicados. Cada mensagem vira uma execução em *Executions*; no editor, *Execute workflow* dispara a mesma simulação.
- Swagger da API bancária e dos endpoints: http://localhost:8000/docs

### Regravar o GIF

```bash
bash scripts/gravar_gif.sh     # sobe a stack, espera ficar pronta e grava docs/demo.gif (requer Docker e ffmpeg)
```

## Usando o Claude

Com `ANTHROPIC_API_KEY` no `.env` (ou `ant auth login`), o agente usa o Claude (`claude-opus-5-5`) para conduzir a conversa e escolher as ferramentas, em loop manual. O que não muda: autenticação, confirmação, alçada, idempotência, limite de passos, mascaramento e os gatilhos de transbordo continuam no código, antes e depois do modelo. O fallback do servidor (`fallbacks: "default"`) cobre recusas, e qualquer falha no turno faz o determinístico assumir. Para rodar a avaliação contra o Claude: `MODO_IA=claude python -m src.avaliacao`.

## Configuração

| Variável | Para quê | Padrão |
|---|---|---|
| `ANTHROPIC_API_KEY` | ativa o cérebro com Claude | vazio (determinístico) |
| `MODO_IA` | `auto`, `simulado` (força determinístico) ou `claude` | `auto` |
| `MODELO_IA` / `ESFORCO_IA` | modelo e esforço do Claude | `claude-opus-5-5` / `medium` |
| `LIMITE_OPERACAO_AGENTE` | alçada do bot por saque/depósito (R$) | `1000` |
| `MAX_PASSOS_POR_TURNO` | chamadas de ferramenta por mensagem | `6` |
| `MAX_FALHAS` | tentativas sem sucesso antes de transbordar | `2` |
| `LIMIAR_SENTIMENTO` | sentimento que transborda | `-0.6` |
| `LIMIAR_RAG` / `RAG_TOP_K` | score mínimo para responder / trechos buscados | `3.0` / `3` |
| `MIN_RESOLUCAO` / `MIN_ACERTO_TRANSBORDO` / `MAX_ALUCINACAO` | gate da avaliação | `0.90` / `0.95` / `0.0` |
| `SLACK_WEBHOOK_URL` | alerta de transbordo prioritário | vazio (simulado) |
| `N8N_WEBHOOK_BASE` | onde o simulador entrega as mensagens | `http://localhost:5678/webhook` |
| `DEMO_ATRASO_MS` | pausa entre mensagens no simulador ao vivo | `0` (compose: `2000`) |

## Publicação

1. **Settings → Pages**: Source *Deploy from a branch*, branch `main`, pasta `/docs`.
2. **Settings → Actions → General**: *Workflow permissions* em **Read and write**.
3. **Actions → Agente de atendimento → Run workflow** (depois roda todo dia às 08:00 de Brasília).
4. Opcional: segredos `SLACK_WEBHOOK_URL` e `ANTHROPIC_API_KEY` (e `MODO_IA: auto` no workflow).

## Do demo à produção

| Hoje (demo) | Em produção |
|---|---|
| API bancária fictícia em memória | core bancário / BFF real, com OAuth2 e mTLS; o executor continua sendo a única porta |
| CPF + data de nascimento | step-up com OTP, biometria ou token do app |
| Webhook do n8n com mensagens simuladas | WhatsApp Business (Meta), chat do app/site, Instagram |
| Fila humana em memória + alerta simulado | Zendesk, Intercom, Freshdesk ou helpdesk interno; Slack/Teams de verdade |
| Base de políticas em Markdown + BM25 | base oficial versionada, embeddings + reranker, revisão por compliance |
| Sentimento por léxico | classificador treinado ou o próprio Claude, com o léxico como piso |
| CSAT simulado | pesquisa real ao encerrar (1–5) |
| Conversas em memória | Postgres/Redis com retenção conforme LGPD; log estruturado para Datadog/Loki |

## Roadmap

- [x] Ferramentas da API bancária com confirmação, alçada e idempotência
- [x] RAG com citação e recusa
- [x] Transbordo com resumo, motivo, prioridade e SLA
- [x] Guardrails por código e avaliação automática no CI
- [x] n8n com workflows que sobem sozinhos
- [ ] Avaliação também contra o Claude, com relatório comparativo
- [ ] Persistência das conversas (Postgres) e retomada após transbordo
- [ ] Canal WhatsApp Business real no workflow do n8n
- [ ] Embeddings + reranker no RAG

## Autor

**Diego Michelsen** · [github.com/diegomichelsen](https://github.com/diegomichelsen)
