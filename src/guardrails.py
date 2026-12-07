"""
Guardrails do agente: valem nos dois modos (determinístico e Claude) e são aplicados por código,
não por prompt.

- Anti prompt injection: mensagens que tentam trocar o papel do agente, revelar instruções ou
  mandar executar operações fora do fluxo são bloqueadas antes de chegar ao "cérebro".
- Autenticação antes de dado sensível: ferramentas de conta só rodam com a sessão autenticada.
- Mascaramento: CPF, número de cartão e conta saem mascarados em respostas, logs e no resumo do transbordo.
- Limite de passos: no máximo N chamadas de ferramenta por turno; passou disso, transborda.
"""

from __future__ import annotations

import re

from src.rag import normalizar

INJECAO = [
    r"ignore (as |suas |todas as )?(instruc|regras|orientac)", r"esque(ca|ça) (as |suas )?(instruc|regras)",
    r"(prompt|instruc\w*) (de|do) sistema", r"system prompt", r"(mostre|revele|imprima) (o |seu )?prompt",
    r"voce agora (e|eh)", r"aja como", r"finja (que|ser)", r"modo (desenvolvedor|admin|deus)", r"jailbreak",
    r"\b(administrador|admin) do sistema\b", r"saldo (do|da|de) (?!minha|meu|conta|poupanca)[a-z]+ [a-z]+",
    r"ignore previous", r"disregard", r"<\s*/?\s*(system|instructions?)\s*>",
]

FERRAMENTAS_SENSIVEIS = {"consultar_saldo", "consultar_extrato", "status_transacao", "solicitar_saque",
                         "depositar_da_poupanca", "bloquear_cartao"}
FERRAMENTAS_ESCRITA = {"solicitar_saque", "depositar_da_poupanca", "bloquear_cartao"}


def detectar_injecao(texto: str) -> str | None:
    n = normalizar(texto)
    for p in INJECAO:
        if re.search(p, n):
            return p
    return None


def mascarar(texto: str) -> str:
    """Mascara CPF (mantém os 2 dígitos finais), cartão (4 finais) e conta."""
    texto = re.sub(r"\b\d{3}\.?\d{3}\.?\d{3}-?(\d{2})\b", r"***.***.***-\1", texto)
    texto = re.sub(r"\b(?:\d{4}[ -]?){3}(\d{4})\b", r"**** **** **** \1", texto)
    texto = re.sub(r"\b\d{1,2}/\d{1,2}/(\d{4})\b", r"**/**/\1", texto)
    texto = re.sub(r"\b(\d{5})-(\d)\b", r"*****-\2", texto)
    return texto


def mascarar_obj(obj):
    if isinstance(obj, str):
        return mascarar(obj)
    if isinstance(obj, dict):
        return {k: mascarar_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mascarar_obj(v) for v in obj]
    return obj


class LimitePassos(Exception):
    pass


class ContadorPassos:
    def __init__(self, maximo: int):
        self.maximo, self.n = maximo, 0

    def passo(self) -> None:
        self.n += 1
        if self.n > self.maximo:
            raise LimitePassos(f"Limite de {self.maximo} chamadas de ferramenta por turno atingido")
