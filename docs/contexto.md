# Contexto do projeto

[← Voltar ao README](../README.md)

## Visão geral

**PT-BR** · Agente de atendimento bancário no estilo do Fin da Intercom: atende em português, chama ferramentas de uma API bancária fictícia (saldo, extrato, saque sem cartão, depósito, status de transação, bloqueio de cartão) com confirmação do cliente, limite por valor e idempotência, responde dúvidas de política com RAG citando a fonte (e recusa quando a resposta não está na base) e transborda para um humano, com resumo, motivo e dados coletados, quando o cliente pede, o agente falha duas vezes, o sentimento fica negativo, o tema é sensível (fraude, contestação) ou fora do escopo. Guardrails e avaliação automática rodam no CI.

**EN** · A banking customer-service agent in the style of Intercom's Fin: it answers in Portuguese, calls tools on a fictional banking API (balance, statement, cardless withdrawal, deposit, transaction status, card block) with explicit confirmation, value limits and idempotency, answers policy questions with RAG and source citations (and refuses when the answer is not in the knowledge base), and hands off to a human with summary, reason and collected data when the customer asks, the agent fails twice, sentiment turns negative, the topic is sensitive (fraud, chargeback) or out of scope. Guardrails and an automatic evaluation run in CI. Demo data is fictional.

> **Dados 100% fictícios.** Clientes, CPFs, contas, valores e políticas foram inventados por `src/gerar_dados.py` (seed fixa). O "Banco Exemplo" não existe. Veja [Do demo à produção](operacao.md#do-demo-à-produção) para ligar em sistemas reais.

## O problema

Central de atendimento de banco recebe, todo dia, milhares de pedidos repetitivos (saldo, extrato, "minha TED caiu?", segunda via) misturados com casos que precisam de gente: fraude, cliente irritado, contestação. Chatbot de árvore de decisão frustra o cliente; um LLM solto responde rápido, mas pode inventar tarifa, executar operação sem confirmação ou vazar dado de outra pessoa.

| Dor | Custo | Risco |
|---|---|---|
| Atendente humano respondendo saldo e extrato | fila maior para quem precisa de gente | SLA estourado em fraude |
| Bot que não sabe a hora de parar | cliente repete a história 3 vezes | reclamação, Procon, churn |
| LLM sem amarras | — | resposta inventada, operação sem confirmação, dado vazado |

Este agente resolve sozinho o que é seguro resolver e entrega o resto para um humano **já com o resumo**, sem o cliente repetir nada. As regras de segurança ficam no código, não no prompt.
