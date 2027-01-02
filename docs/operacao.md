# Operação: instalar, configurar e publicar

[← Voltar ao README](../README.md)

## Rodando na sua máquina

```bash
git clone https://github.com/diegomichelsen/ai-support-agent.git
cd ai-support-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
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

1. **Settings → Pages**: Source **GitHub Actions**.
2. **Actions → Agente de atendimento → Run workflow** (depois roda a cada merge na `main` e todo dia às 08:00 de Brasília).
3. O resultado do dia vai direto para o painel publicado. Os arquivos em `docs/` são o retrato usado offline e no Docker.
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
