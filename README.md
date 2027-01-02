# 🤖 Agente de atendimento com transbordo para humano

**Agente de atendimento bancário com IA que resolve o que é seguro e entrega o resto para um humano, já com o resumo.**

[![Agente de atendimento](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/atendimento.yml/badge.svg)](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/atendimento.yml)
[![Testes](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/testes.yml/badge.svg)](https://github.com/diegomichelsen/ai-support-agent/actions/workflows/testes.yml)
![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![Testes](https://img.shields.io/badge/testes-47%20passando-brightgreen)
![Avaliação](https://img.shields.io/badge/avaliação-30%2F30%20casos-brightgreen)
![n8n](https://img.shields.io/badge/n8n-orquestração-EA4B71?logo=n8n&logoColor=white)
![Licença](https://img.shields.io/badge/licença-MIT-blue)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white)
![Claude](https://img.shields.io/badge/Claude-D97757?logo=claude&logoColor=white)
![RAG](https://img.shields.io/badge/RAG-0F766E)
![Humano no circuito](https://img.shields.io/badge/Humano%20no%20circuito-5A4FCF)

👉 **[Demo ao vivo](https://diegomichelsen.github.io/ai-support-agent/)** · [Arquitetura](docs/arquitetura.md) · [Regras e guardrails](docs/regras-e-guardrails.md) · [Operação](docs/operacao.md)

![Demonstração: 8 clientes em paralelo, raciocínio e ferramentas do agente, transbordo para humano e métricas](docs/demo.gif)

> **EN** · Banking support agent: tool use with explicit confirmation, RAG with cited sources, code-level guardrails and human handoff, orchestrated by n8n and evaluated in CI. All demo data is fictional.

## 🔎 Problema

Centrais de atendimento recebem pedidos repetitivos (saldo, extrato, status de TED) misturados com casos que precisam de gente, como fraude e contestação. Um bot de árvore de decisão frustra o cliente; um LLM solto pode inventar uma tarifa ou executar uma operação sem confirmação.

## 💡 Solução

- **Ferramentas com controle:** saque e depósito só rodam com autenticação, confirmação do cliente e limite de valor.
- **Respostas com fonte:** dúvidas de política usam RAG com citação; sem resposta na base, o agente recusa.
- **Transbordo com contexto:** o humano recebe resumo, motivo, prioridade e SLA.
- **Regras no código, não no prompt:** valem igual no modo determinístico e com o Claude.

## 📊 Resultados

Simulação com 8 clientes fictícios em paralelo, no modo determinístico:

| Indicador | Resultado |
|---|---|
| Resolução automática | **62,5%** (5 de 8 conversas) |
| Avaliação automática | **30 de 30 casos**, com 0% de alucinação |
| Operações duplicadas | **0** em 4 escritas |
| Testes automatizados | **47** |

<details>
<summary>Ver os 8 cenários</summary>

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

</details>

## 🏗️ Arquitetura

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

Camadas, arquivos e decisões de qualidade em [docs/arquitetura.md](docs/arquitetura.md).

## 🚀 Como rodar

```bash
git clone https://github.com/diegomichelsen/ai-support-agent.git
cd ai-support-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
python -m src.atendimento   # simulação, avaliação e painel
pytest                      # testes
```

O painel fica em `docs/index.html` e funciona offline, sem chave de API. Para subir a API com o n8n, use `docker compose up --build`. Variáveis, uso com o Claude e publicação em [docs/operacao.md](docs/operacao.md).

## 📚 Documentação

| Documento | Conteúdo |
|---|---|
| [Arquitetura](docs/arquitetura.md) | camadas, estrutura do repositório, qualidade e confiabilidade |
| [Regras e guardrails](docs/regras-e-guardrails.md) | regras de negócio, proteções e critérios da avaliação |
| [Operação](docs/operacao.md) | instalação, n8n, configuração, publicação e caminho até a produção |
| [Contexto](docs/contexto.md) | o problema em detalhe e a visão geral (PT e EN) |
| [Segurança](SECURITY.md) | como avisar uma falha e o que protege o projeto |
| [Como contribuir](CONTRIBUTING.md) | ambiente, verificações e padrão de commits |
| [Changelog](CHANGELOG.md) | histórico de mudanças |

## 🗺️ Roadmap

- [x] Ferramentas da API bancária com confirmação, alçada e idempotência
- [x] RAG com citação e recusa
- [x] Transbordo com resumo, motivo, prioridade e SLA
- [x] Guardrails por código e avaliação automática no CI
- [x] n8n com workflows que sobem sozinhos
- [ ] Avaliação também contra o Claude, com relatório comparativo
- [ ] Persistência das conversas (Postgres) e retomada após transbordo
- [ ] Canal WhatsApp Business real no workflow do n8n
- [ ] Embeddings + reranker no RAG

## 👤 Licença e autor

Distribuído sob a licença [MIT](LICENSE). Clientes, CPFs, contas e políticas são fictícios.

**Diego Michelsen** · [Portfólio](https://diegomichelsen.github.io/) · [LinkedIn](https://www.linkedin.com/in/diegomichelsen/)
