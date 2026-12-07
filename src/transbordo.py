"""
Transbordo para humano: decide fila, prioridade e SLA e monta o pacote que o atendente recebe
(resumo, motivo e dados já coletados), para o cliente não precisar repetir nada.
"""

from __future__ import annotations

from src.banco import brl
from src.guardrails import mascarar

MOTIVOS = {
    "pedido_cliente": "Cliente pediu atendimento humano",
    "falha_repetida": "Agente não resolveu em 2 tentativas",
    "sentimento_negativo": "Sentimento negativo",
    "tema_sensivel": "Tema sensível (fraude/contestação)",
    "baixa_confianca": "Baixa confiança na resposta",
    "fora_escopo": "Fora do escopo do agente",
    "limite_passos": "Limite de passos do agente",
}
# motivo → (prioridade, SLA em minutos)
PRIORIDADE = {"tema_sensivel": ("alta", 2), "sentimento_negativo": ("media", 5), "falha_repetida": ("media", 10),
              "limite_passos": ("media", 10), "pedido_cliente": ("normal", 15), "baixa_confianca": ("normal", 15), "fora_escopo": ("normal", 30)}
ASSUNTOS = {"saldo": "consulta de saldo", "extrato": "extrato/cobrança", "status_transacao": "status de transação", "saque": "saque sem cartão",
            "deposito": "depósito", "bloquear_cartao": "bloqueio de cartão", "politica": "dúvida sobre políticas", "fraude": "compra não reconhecida",
            "contestacao": "contestação de compra", "fora_escopo": "assunto fora do escopo", "falar_humano": "pedido de atendente"}


CANAIS = {"chat": "chat do site", "whatsapp": "WhatsApp", "app": "app"}


def fila_para(motivo: str, intencoes: list[str], texto: str) -> str:
    if "fraude" in intencoes:
        return "Prevenção a fraudes"
    if "contestacao" in intencoes:
        return "Contestação"
    if motivo == "fora_escopo":
        t = texto.lower()
        return "Crédito imobiliário" if ("financiamento" in t or "imobili" in t) else "Produtos e crédito"
    return "Atendimento geral"


def pacote(conversa, motivo: str, cliente: dict | None) -> dict:
    intencoes = list(dict.fromkeys(i for i in conversa.intencoes
                                   if i not in ("autenticacao", "confirmacao", "negacao", "agradecimento", "saudacao", "valor", "desconhecida")))
    if len(intencoes) > 1 and "politica" in intencoes:
        intencoes.remove("politica")
    prioridade, sla = PRIORIDADE.get(motivo, ("normal", 15))
    ultimo = conversa.textos_cliente[-1] if conversa.textos_cliente else ""
    fila = fila_para(motivo, intencoes, " ".join(conversa.textos_cliente))
    nome = cliente["nome"] if cliente else None
    canal = CANAIS.get(conversa.canal, conversa.canal)
    identificacao = "autenticado" if conversa.autenticado else "identificado pelo número/conta do canal, identidade ainda não confirmada"
    assunto = ", ".join(dict.fromkeys(ASSUNTOS.get(i, i) for i in intencoes)) or "não identificado"
    partes = [f"{nome or 'Cliente'} ({identificacao}) via {canal}.",
              f"Assunto: {assunto}."]
    if conversa.valores:
        partes.append("Valores citados: " + ", ".join(brl(v) for v in dict.fromkeys(conversa.valores)) + ".")
    if conversa.transacoes:
        partes.append("Transações citadas: " + ", ".join(dict.fromkeys(conversa.transacoes)) + ".")
    if conversa.operacoes:
        partes.append("Já feito pelo agente: " + "; ".join(conversa.operacoes) + ".")
    partes.append(f"Motivo do transbordo: {MOTIVOS.get(motivo, motivo).lower()}.")
    dados = {
        "cliente": nome or "não identificado",
        "cpf": mascarar(cliente["cpf"]) if (cliente and conversa.autenticado) else "não informado",
        "autenticado": conversa.autenticado,
        "canal": conversa.canal,
        "intencoes": intencoes,
        "valores": [brl(v) for v in dict.fromkeys(conversa.valores)],
        "transacoes": list(dict.fromkeys(conversa.transacoes)),
        "sentimento": round(min(conversa.sentimentos), 2) if conversa.sentimentos else 0.0,
        "tentativas_sem_sucesso": conversa.falhas,
    }
    return {"motivo": motivo, "motivo_label": MOTIVOS.get(motivo, motivo), "prioridade": prioridade, "sla_min": sla, "fila": fila,
            "resumo": " ".join(partes), "dados_coletados": dados, "ultima_mensagem": mascarar(ultimo)}
