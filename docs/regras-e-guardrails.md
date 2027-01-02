# Regras, guardrails e avaliação

[← Voltar ao README](../README.md)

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

## Resultados completos da demonstração

Execução de referência (`python -m src.atendimento`, cérebro determinístico, 8 clientes em paralelo):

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
