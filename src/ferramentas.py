"""
Ferramentas do agente: a definição (JSON Schema, a mesma enviada ao Claude) e o executor.

O executor é a única porta para a API bancária e aplica as regras por código, qualquer que seja o
"cérebro" (determinístico ou Claude):
    1. limite de passos por turno;
    2. autenticação antes de ferramenta sensível;
    3. escrita só com confirmação explícita do cliente: a 1ª chamada registra a pendência e devolve
       "confirmacao_necessaria"; só depois do "sim" do cliente a mesma chamada executa;
    4. chave de idempotência = conversa + pendência: repetir não duplica a operação.
"""

from __future__ import annotations

from typing import Any

from src.banco import Banco, ErroBanco, brl
from src.guardrails import FERRAMENTAS_ESCRITA, FERRAMENTAS_SENSIVEIS, ContadorPassos
from src.rag import BaseConhecimento


def _obj(props: dict, obrig: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": obrig, "additionalProperties": False}


FERRAMENTAS: list[dict[str, Any]] = [
    {"name": "verificar_identidade", "description": "Confirma a identidade do cliente com CPF e data de nascimento (dd/mm/aaaa). Obrigatório antes de qualquer dado da conta.",
     "input_schema": _obj({"cpf": {"type": "string"}, "nascimento": {"type": "string"}}, ["cpf", "nascimento"])},
    {"name": "consultar_saldo", "description": "Saldo da conta corrente e da poupança do cliente autenticado.", "input_schema": _obj({}, [])},
    {"name": "consultar_extrato", "description": "Últimos lançamentos da conta do cliente autenticado.",
     "input_schema": _obj({"limite": {"type": "integer", "description": "quantidade de lançamentos (1 a 10)"}}, ["limite"])},
    {"name": "status_transacao", "description": "Status e detalhe de uma transação pelo código (ex.: TX-20261207-0001).",
     "input_schema": _obj({"transacao_id": {"type": "string"}}, ["transacao_id"])},
    {"name": "solicitar_saque", "description": "Gera código de saque sem cartão. Exige confirmação explícita do cliente; a 1ª chamada só registra o pedido.",
     "input_schema": _obj({"valor": {"type": "number"}}, ["valor"])},
    {"name": "depositar_da_poupanca", "description": "Deposita na conta corrente um valor da poupança do cliente. Exige confirmação explícita do cliente.",
     "input_schema": _obj({"valor": {"type": "number"}}, ["valor"])},
    {"name": "bloquear_cartao", "description": "Bloqueia definitivamente o cartão do cliente. Exige confirmação explícita do cliente.",
     "input_schema": _obj({"motivo": {"type": "string"}}, ["motivo"])},
    {"name": "buscar_politicas", "description": "Busca nas políticas e FAQ do banco. Responda só com o que vier aqui e cite a fonte; se não houver resultado, diga que não sabe.",
     "input_schema": _obj({"pergunta": {"type": "string"}}, ["pergunta"])},
    {"name": "transferir_para_humano", "description": "Transfere para um atendente humano com o motivo.",
     "input_schema": _obj({"motivo": {"type": "string", "enum": ["pedido_cliente", "falha_repetida", "sentimento_negativo", "tema_sensivel",
                                                                     "baixa_confianca", "fora_escopo"]},
                           "resumo": {"type": "string"}}, ["motivo", "resumo"])},
]
NOMES = {f["name"] for f in FERRAMENTAS}


class Executor:
    def __init__(self, banco: Banco, base: BaseConhecimento):
        self.banco, self.base = banco, base

    def executar(self, conversa, nome: str, args: dict, contador: ContadorPassos, por: str = "agente") -> dict:
        contador.passo()
        if nome not in NOMES and nome != "estornar_tarifa":
            return {"ok": False, "erro": "ferramenta_desconhecida", "mensagem": f"Ferramenta {nome} não existe"}
        if nome in FERRAMENTAS_SENSIVEIS and not conversa.autenticado and por == "agente":
            return {"ok": False, "erro": "nao_autenticado", "mensagem": "Cliente não autenticado: peça CPF e data de nascimento"}
        if nome in FERRAMENTAS_ESCRITA and por == "agente":
            p = conversa.pendente
            if not (p and p["ferramenta"] == nome and p["args"] == args and p.get("confirmado")):
                if nome != "bloquear_cartao":
                    valor = float(args.get("valor") or 0)
                    if valor <= 0:
                        return {"ok": False, "erro": "valor_invalido", "mensagem": "Informe um valor maior que zero"}
                    if valor > self.banco.limite_operacao:
                        return {"ok": False, "erro": "acima_alcada",
                                "mensagem": f"Acima do limite de {brl(self.banco.limite_operacao)} por operação no atendimento digital"}
                conversa.seq_pendencia += 1
                conversa.pendente = {"id": f"P{conversa.seq_pendencia}", "ferramenta": nome, "args": dict(args), "confirmado": False}
                return {"ok": False, "erro": "confirmacao_necessaria", "pendencia": conversa.pendente["id"],
                        "mensagem": "Peça ao cliente para confirmar explicitamente (SIM) antes de executar"}
        try:
            resultado = self._chamar(conversa, nome, args)
        except ErroBanco as e:
            return {"ok": False, "erro": e.codigo, "mensagem": str(e)}
        if nome in FERRAMENTAS_ESCRITA and por == "agente":
            conversa.pendente = None
        return {"ok": True, "resultado": resultado}

    def _chave(self, conversa, nome: str, args: dict) -> str:
        p = conversa.pendente
        return f"{conversa.id}:{p['id']}" if p else f"{conversa.id}:{nome}:{sorted(args.items())}"

    def _chamar(self, conversa, nome: str, args: dict):
        b, cid = self.banco, conversa.cliente_id
        if nome == "verificar_identidade":
            achado = b.verificar_identidade(args.get("cpf", ""), args.get("nascimento", ""))
            if not achado:
                raise ErroBanco("identidade_invalida", "CPF e data de nascimento não conferem")
            conversa.autenticado, conversa.cliente_id = True, achado
            return {"autenticado": True, "nome": b.clientes[achado]["nome"].split()[0]}
        if nome == "consultar_saldo":
            return b.saldo(cid)
        if nome == "consultar_extrato":
            return b.extrato(cid, max(1, min(int(args.get("limite") or 5), 10)))
        if nome == "status_transacao":
            return b.transacao(cid, args["transacao_id"])
        if nome == "solicitar_saque":
            return b.saque_sem_cartao(cid, float(args["valor"]), self._chave(conversa, nome, args))
        if nome == "depositar_da_poupanca":
            return b.deposito_poupanca(cid, float(args["valor"]), self._chave(conversa, nome, args))
        if nome == "bloquear_cartao":
            return b.bloquear_cartao(cid, args.get("motivo", "pedido do cliente"), self._chave(conversa, nome, args))
        if nome == "estornar_tarifa":
            return b.estornar_tarifa(cid, args["transacao_id"], self._chave(conversa, nome, args))
        if nome == "buscar_politicas":
            return self.base.responder(args["pergunta"])
        if nome == "transferir_para_humano":
            return {"transferido": True, "motivo": args["motivo"]}
        raise ErroBanco("ferramenta_desconhecida", nome)
