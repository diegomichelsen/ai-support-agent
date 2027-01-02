# Arquitetura

[← Voltar ao README](../README.md)

## Visão geral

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
├── tests/                  # test_atendimento.py · test_release.py
├── data/                   # clientes.json, base_conhecimento/*.md, cenarios.json, avaliacao.json
├── n8n/workflows/          # atendimento-agente, atendente-humano, monitor-fila (gerados por scripts/gerar_workflows.py)
├── docs/                   # GitHub Pages: index.html (painel) · resultado.json · demo.gif
├── scripts/                # gerar_workflows.py · gravar_gif.py · gravar_gif.sh · notas_release.py
├── output/                 # gerado em runtime: atendimentos.xlsx, auditoria.jsonl, execucao.log
├── docker-compose.yml      # API + n8n (importa e publica os workflows sozinho)
└── .github/workflows/      # testes.yml (push/PR) · atendimento.yml (diário e a cada merge) · release.yml (versão nova)
```

## Qualidade e confiabilidade

- **47 testes** (`pytest`): idempotência e limites do banco, RAG (citação, recusa, frase inventada), intenções e sentimento, injeção, mascaramento, limite de passos, executor (autenticação e confirmação), cada motivo de transbordo, pacote do humano, reenvio de mensagem, humano assumindo, os 8 cenários em paralelo, gate da avaliação, painel embutido, a API (idempotência HTTP e fluxo do n8n) e as notas de versão.
- **CI antes de tudo**: lint (ruff), testes, avaliação e checagem de que dados e workflows do n8n batem com os geradores, a cada push e PR, além de subir a imagem Docker e conferir `/health`. O painel só é publicado se o gate passar, direto no GitHub Pages, sem gravar na `main`.
- **Validação de entrada**: cenário sem campos obrigatórios é descartado e logado; API rejeita escrita sem `Idempotency-Key` e valor ≤ 0.
- **Reprodutível**: dados com seed fixa e cérebro determinístico; o mesmo texto sempre gera a mesma decisão.
- **Sem credenciais no código**: tudo por variável de ambiente; segredos só via `secrets.*` no Actions.
- **Degradação segura**: sem `ANTHROPIC_API_KEY` o agente roda determinístico; se o Claude falhar ou recusar num turno, o determinístico assume aquele turno. Sem Slack o alerta é simulado; sem n8n o simulador roda direto na API.
