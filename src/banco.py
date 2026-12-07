"""
Core bancário fictício: a "API bancária" que o agente chama por ferramentas.

Exposto também como API REST em src/api/main.py (/banco/...). Regras que valem aqui, independente
de quem chama (bot, humano ou outro sistema):
    - escritas (saque, depósito, bloqueio, estorno) exigem chave de idempotência: repetir a mesma
      chave devolve a mesma operação, sem duplicar;
    - limite por operação (alçada do canal digital) e limite diário de saque;
    - saldo nunca fica negativo.
"""

from __future__ import annotations

import copy
import hashlib
import json
import threading
from datetime import datetime
from pathlib import Path


class ErroBanco(Exception):
    """Erro de regra de negócio, com código estável para o agente decidir o próximo passo."""

    def __init__(self, codigo: str, mensagem: str):
        super().__init__(mensagem)
        self.codigo = codigo


def brl(valor: float) -> str:
    s = f"{abs(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"{'-' if valor < 0 else ''}R$ {s}"


def so_digitos(texto: str) -> str:
    return "".join(ch for ch in texto if ch.isdigit())


class Banco:
    def __init__(self, arquivo: Path, limite_operacao: float = 1000.0):
        dados = json.loads(Path(arquivo).read_text(encoding="utf-8"))
        self._original = dados
        self.limite_operacao = limite_operacao
        self._lock = threading.RLock()
        self.reiniciar()

    def reiniciar(self) -> None:
        with self._lock:
            dados = copy.deepcopy(self._original)
            self.data_referencia = dados["data_referencia"]
            self.clientes = {c["id"]: c for c in dados["clientes"]}
            self._idempotencia: dict[str, dict] = {}
            self._seq = 0
            self.operacoes: list[dict] = []

    # ------------------------------------------------------------ leitura
    def _cliente(self, cliente_id: str) -> dict:
        if cliente_id not in self.clientes:
            raise ErroBanco("cliente_inexistente", f"Cliente {cliente_id} não encontrado")
        return self.clientes[cliente_id]

    def verificar_identidade(self, cpf: str, nascimento: str) -> str | None:
        """Retorna o id do cliente se CPF e data de nascimento (dd/mm/aaaa ou aaaa-mm-dd) conferem."""
        cpf, nasc = so_digitos(cpf), nascimento.strip()
        if "/" in nasc:
            d, m, a = nasc.split("/")
            nasc = f"{a}-{m.zfill(2)}-{d.zfill(2)}"
        for c in self.clientes.values():
            if so_digitos(c["cpf"]) == cpf and c["nascimento"] == nasc:
                return c["id"]
        return None

    def saldo(self, cliente_id: str) -> dict:
        c = self._cliente(cliente_id)
        return {"saldo": c["conta"]["saldo"], "poupanca": c["conta"]["poupanca"], "conta": c["conta"]["numero"]}

    def extrato(self, cliente_id: str, limite: int = 5) -> list[dict]:
        c = self._cliente(cliente_id)
        return [dict(t) for t in c["transacoes"][-limite:]][::-1]

    def transacao(self, cliente_id: str, transacao_id: str) -> dict:
        c = self._cliente(cliente_id)
        for t in c["transacoes"]:
            if t["id"].upper() == transacao_id.upper():
                return dict(t)
        raise ErroBanco("transacao_inexistente", f"Transação {transacao_id} não encontrada nesta conta")

    def cartao(self, cliente_id: str) -> dict:
        return dict(self._cliente(cliente_id)["cartao"])

    # ------------------------------------------------------------ escrita (idempotente)
    def _escrever(self, chave: str, fn) -> dict:
        if not chave:
            raise ErroBanco("sem_idempotencia", "Escrita sem chave de idempotência")
        with self._lock:
            if chave in self._idempotencia:
                return {**self._idempotencia[chave], "repetida": True}
            resultado = fn()
            self._idempotencia[chave] = resultado
            self.operacoes.append(resultado)
            return {**resultado, "repetida": False}

    def _nova_tx(self, c: dict, descricao: str, valor: float, status: str = "concluida") -> dict:
        self._seq += 1
        tx = {"id": f"TX-{self.data_referencia.replace('-', '')}-{7000 + self._seq}", "data": datetime.now().replace(microsecond=0).isoformat(),
              "descricao": descricao, "valor": round(valor, 2), "status": status}
        c["transacoes"].append(tx)
        return tx

    def _checar_valor(self, valor: float) -> None:
        if valor <= 0:
            raise ErroBanco("valor_invalido", "O valor precisa ser maior que zero")
        if valor > self.limite_operacao:
            raise ErroBanco("acima_alcada", f"Acima do limite de {brl(self.limite_operacao)} por operação no atendimento digital")

    def saque_sem_cartao(self, cliente_id: str, valor: float, chave: str) -> dict:
        c = self._cliente(cliente_id)

        def fazer():
            self._checar_valor(valor)
            conta = c["conta"]
            if conta["sacado_hoje"] + valor > conta["limite_saque_diario"]:
                raise ErroBanco("limite_diario", f"Ultrapassa o limite diário de {brl(conta['limite_saque_diario'])}")
            if valor > conta["saldo"]:
                raise ErroBanco("saldo_insuficiente", "Saldo insuficiente")
            conta["saldo"] = round(conta["saldo"] - valor, 2)
            conta["sacado_hoje"] += valor
            tx = self._nova_tx(c, "Saque sem cartão · código gerado", -valor)
            codigo = str(int(hashlib.sha256(chave.encode()).hexdigest(), 16) % 10**8).zfill(8)
            return {"operacao": "saque", "cliente_id": cliente_id, "valor": valor, "transacao_id": tx["id"],
                    "codigo_saque": f"{codigo[:4]} {codigo[4:]}", "validade_min": 30, "saldo": conta["saldo"]}
        return self._escrever(chave, fazer)

    def deposito_poupanca(self, cliente_id: str, valor: float, chave: str) -> dict:
        c = self._cliente(cliente_id)

        def fazer():
            self._checar_valor(valor)
            conta = c["conta"]
            if valor > conta["poupanca"]:
                raise ErroBanco("saldo_insuficiente", "Saldo insuficiente na poupança")
            conta["poupanca"] = round(conta["poupanca"] - valor, 2)
            conta["saldo"] = round(conta["saldo"] + valor, 2)
            tx = self._nova_tx(c, "Depósito · da poupança", valor)
            return {"operacao": "deposito", "cliente_id": cliente_id, "valor": valor, "transacao_id": tx["id"], "saldo": conta["saldo"]}
        return self._escrever(chave, fazer)

    def bloquear_cartao(self, cliente_id: str, motivo: str, chave: str) -> dict:
        c = self._cliente(cliente_id)

        def fazer():
            ja = c["cartao"]["status"] == "bloqueado"
            c["cartao"]["status"] = "bloqueado"
            return {"operacao": "bloqueio_cartao", "cliente_id": cliente_id, "final": c["cartao"]["final"], "motivo": motivo,
                    "ja_bloqueado": ja}
        return self._escrever(chave, fazer)

    def estornar_tarifa(self, cliente_id: str, transacao_id: str, chave: str) -> dict:
        """Operação de back-office: só o atendente humano usa (não é ferramenta do bot)."""
        c = self._cliente(cliente_id)

        def fazer():
            t = self.transacao(cliente_id, transacao_id)
            for orig in c["transacoes"]:
                if orig["id"] == t["id"]:
                    orig["status"] = "estornada"
            c["conta"]["saldo"] = round(c["conta"]["saldo"] - t["valor"], 2)
            tx = self._nova_tx(c, f"Estorno · {t['descricao']}", -t["valor"])
            return {"operacao": "estorno", "cliente_id": cliente_id, "valor": -t["valor"], "transacao_id": tx["id"]}
        return self._escrever(chave, fazer)
