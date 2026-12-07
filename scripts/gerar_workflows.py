"""
Gera os workflows do n8n em n8n/workflows/ (importados e publicados no `docker compose up`).

    python scripts/gerar_workflows.py

Manter os workflows como código evita JSON editado à mão e garante ids fixos: cada
`docker compose up` reimporta por cima, sem duplicar.
"""

from __future__ import annotations

import json
import uuid
from pathlib import Path

PASTA = Path(__file__).resolve().parent.parent / "n8n" / "workflows"
API = "http://api:8000"
NS = uuid.UUID("3b8f6d2a-7c41-4e9a-b2d5-8e1f0a6c4d73")


def uid(nome: str) -> str:
    return str(uuid.uuid5(NS, nome))


def nota(nome, texto, pos, largura=640, altura=200, cor=None):
    p = {"content": texto, "width": largura, "height": altura}
    if cor:
        p["color"] = cor
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.stickyNote", "typeVersion": 1, "position": pos, "parameters": p}


def webhook(nome, caminho, pos):
    # responseMode lastNode: o canal só recebe o 200 depois que o fluxo inteiro rodou (mensagens em ordem)
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.webhook", "typeVersion": 2, "position": pos,
            "webhookId": uid("hook-" + caminho),
            "parameters": {"httpMethod": "POST", "path": caminho, "responseMode": "lastNode", "options": {}}}


def http(nome, metodo, rota, pos, corpo=None):
    p = {"method": metodo, "url": f"{API}{rota}", "options": {"timeout": 120000}}
    if corpo:
        p.update({"sendBody": True, "specifyBody": "json", "jsonBody": corpo})
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.httpRequest", "typeVersion": 4.2, "position": pos, "parameters": p}


def se(nome, esquerda, operador, direita, pos):
    cond = {"id": uid(nome + "-c"), "leftValue": esquerda, "rightValue": direita, "operator": operador}
    return {"id": uid(nome), "name": nome, "type": "n8n-nodes-base.if", "typeVersion": 2.2, "position": pos,
            "parameters": {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "loose", "version": 2},
                                          "conditions": [cond], "combinator": "and"}, "options": {}}}


def ligar(*pares):
    con: dict = {}
    for origem, destino, *saida in pares:
        idx = saida[0] if saida else 0
        lista = con.setdefault(origem, {"main": []})["main"]
        while len(lista) <= idx:
            lista.append([])
        lista[idx].append({"node": destino, "type": "main", "index": 0})
    return con


def workflow(id_, nome, nos, conexoes):
    return {"id": id_, "name": nome, "active": False, "pinData": {}, "nodes": nos, "connections": conexoes,
            "settings": {"executionOrder": "v1", "timezone": "America/Sao_Paulo", "saveManualExecutions": True,
                         "saveDataSuccessExecution": "all", "saveDataErrorExecution": "all"}}


AGENTE = "1. Agente (guardrails + RAG + ferramentas)"
RESP_AGENTE = "={{ JSON.stringify($('" + AGENTE + "').item.json) }}"


def atendimento():
    nos = [
        nota("Sobre", "## Agente de atendimento com transbordo\nCanal → agente (guardrails, RAG com citação, ferramentas da API bancária com confirmação e idempotência) → resposta no canal ou fila humana com resumo, motivo e dados coletados.\n\n**Como ver rodando:** clique em *Execute workflow* (simulação dos 8 clientes) ou use o botão ▶ Executar do painel em http://localhost:8000 — cada mensagem vira uma execução na aba *Executions*.",
             [-460, -320], 1180, 220),
        nota("Canais", "### Entrada\nEm produção: WhatsApp Business (Meta), chat do app/site e Instagram apontam para este webhook.", [-460, -60], 400, 520, 7),
        webhook("Canal · nova mensagem", "atendimento", [-400, 120]),
        {"id": uid("manual"), "name": "Executar simulação (8 clientes)", "type": "n8n-nodes-base.manualTrigger", "typeVersion": 1,
         "position": [-400, 320], "parameters": {}},
        http("Disparar clientes fictícios", "POST", "/simulador/disparar", [-160, 320], "={{ JSON.stringify({ reiniciar: true }) }}"),
        http(AGENTE, "POST", "/agente/mensagem", [-120, 120], "={{ JSON.stringify($json.body) }}"),
        se("Transbordo?", "={{ $json.status }}", {"type": "string", "operation": "equals"}, "transbordo", [140, 120]),
        http("2. Fila humana + alerta (prioridade)", "POST", "/transbordo/fila", [400, -20], "={{ JSON.stringify({ conversa_id: $json.conversa_id }) }}"),
        http("3. Responder no canal", "POST", "/canal/enviar", [660, 120], RESP_AGENTE),
        nota("Decisão", "### Transbordo\nO agente transborda quando o cliente pede, falha 2 vezes, o sentimento é negativo, o tema é sensível (fraude/contestação, prioridade alta) ou está fora do escopo / com baixa confiança.",
             [80, 340], 520, 150, 5),
    ]
    con = ligar(
        ("Canal · nova mensagem", AGENTE),
        ("Executar simulação (8 clientes)", "Disparar clientes fictícios"),
        (AGENTE, "Transbordo?"),
        ("Transbordo?", "2. Fila humana + alerta (prioridade)", 0),
        ("Transbordo?", "3. Responder no canal", 1),
        ("2. Fila humana + alerta (prioridade)", "3. Responder no canal"),
    )
    return workflow("supAtendimento1", "Atendimento · agente com transbordo", nos, con)


def humano():
    nos = [
        nota("Sobre", "## Atendente humano\nO atendente assume a conversa já com resumo, motivo e dados coletados, responde e pode executar ações de back-office (bloqueio de cartão, estorno). Ao encerrar, registra o CSAT.", [-60, -260], 820, 180),
        webhook("Ação do atendente", "humano", [0, 0]),
        http("Aplicar ação (assumir/responder/encerrar)", "POST", "/humano/acao", [260, 0], "={{ JSON.stringify($json.body) }}"),
        se("Encerrou?", "={{ $('Ação do atendente').item.json.body.tipo }}", {"type": "string", "operation": "equals"}, "encerrar", [520, 0]),
        {"id": uid("csat"), "name": "Pesquisa CSAT registrada", "type": "n8n-nodes-base.noOp", "typeVersion": 1, "position": [760, -100], "parameters": {}},
        http("Responder no canal", "POST", "/canal/enviar", [760, 100], "={{ JSON.stringify({ respostas: [$('Ação do atendente').item.json.body.texto].filter(Boolean) }) }}"),
    ]
    con = ligar(("Ação do atendente", "Aplicar ação (assumir/responder/encerrar)"), ("Aplicar ação (assumir/responder/encerrar)", "Encerrou?"),
                ("Encerrou?", "Pesquisa CSAT registrada", 0), ("Encerrou?", "Responder no canal", 1))
    return workflow("supHumano000001", "Atendimento · atendente humano", nos, con)


def monitor():
    nos = [
        nota("Sobre", "## Monitor da fila humana\nA cada 5 min: alerta (Slack) para transbordo esperando além do SLA da prioridade (alta 2 min · média 5-10 min · normal 15-30 min).", [-60, -240], 760, 170),
        {"id": uid("cron"), "name": "A cada 5 minutos", "type": "n8n-nodes-base.scheduleTrigger", "typeVersion": 1.2, "position": [0, 0],
         "parameters": {"rule": {"interval": [{"field": "minutes", "minutesInterval": 5}]}}},
        http("Verificar SLA da fila", "GET", "/transbordo/sla", [260, 0]),
        se("Fora do SLA?", "={{ $json.alertas_novos.length }}", {"type": "number", "operation": "gt"}, 0, [500, 0]),
        {"id": uid("slack"), "name": "Alerta enviado (Slack)", "type": "n8n-nodes-base.noOp", "typeVersion": 1, "position": [740, -100], "parameters": {}},
        {"id": uid("ok"), "name": "Fila em dia", "type": "n8n-nodes-base.noOp", "typeVersion": 1, "position": [740, 100], "parameters": {}},
    ]
    con = ligar(("A cada 5 minutos", "Verificar SLA da fila"), ("Verificar SLA da fila", "Fora do SLA?"),
                ("Fora do SLA?", "Alerta enviado (Slack)", 0), ("Fora do SLA?", "Fila em dia", 1))
    return workflow("supMonitorFila1", "Atendimento · monitor da fila humana", nos, con)


if __name__ == "__main__":
    PASTA.mkdir(parents=True, exist_ok=True)
    for nome, wf in (("atendimento-agente", atendimento()), ("atendente-humano", humano()), ("monitor-fila", monitor())):
        (PASTA / f"{nome}.json").write_text(json.dumps(wf, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"n8n/workflows/{nome}.json · {len(wf['nodes'])} nós")
