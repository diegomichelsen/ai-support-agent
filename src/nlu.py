"""
Entendimento da mensagem no modo determinístico: intenção, entidades e sentimento.

Regras explícitas e testáveis (sem modelo): o mesmo texto sempre gera a mesma decisão, o que
torna a demo e o CI reprodutíveis. Com ANTHROPIC_API_KEY o agente usa o Claude para conduzir a
conversa (src/llm.py), mas os sinais de segurança daqui continuam valendo antes de qualquer resposta.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from src.rag import normalizar

# Ordem importa: a primeira regra que casar define a intenção.
INTENCOES: list[tuple[str, list[str]]] = [
    ("fraude", [r"nao reconhec", r"nao fiz", r"nao fui eu", r"clonad", r"golpe", r"fraude", r"roubad", r"invadi", r"hackea"]),
    ("contestacao", [r"contest", r"chargeback", r"estorno de compra"]),
    ("falar_humano", [r"atendente", r"\bhumano\b", r"pessoa de verdade", r"falar com (alguem|uma pessoa|um gerente)", r"\bgerente\b"]),
    ("fora_escopo", [r"financiament", r"imobiliari", r"consorcio", r"renegoci", r"emprestimo", r"investiment", r"previdencia",
                     r"seguro de vida", r"abrir (uma )?conta", r"cartao de credito novo", r"aumentar (o )?limite do cartao"]),
    ("bloquear_cartao", [r"bloque\w* (o |meu )?cartao", r"perdi (o |meu )?cartao", r"cartao (perdido|extraviado)"]),
    ("saque", [r"\bsac(ar|o|ue)\b", r"\bsaque\b"]),
    ("deposito", [r"deposit"]),
    ("status_transacao", [r"\btx-\d", r"\bstatus\b", r"pendente", r"por que (a|o) .* (esta|ta)"]),
    ("extrato", [r"extrato", r"movimenta", r"lancamento", r"ultimas transac", r"cobra(ram|nca|do)"]),
    ("saldo", [r"\bsaldo\b", r"quanto (eu )?tenho"]),
]
CONFIRMA = r"^(sim|confirmo|confirmado|pode( fazer| seguir)?|isso|ok|positivo|claro|manda)\b"
NEGA = r"^(nao|cancela|cancelar|desisto|negativo|deixa)\b"
AGRADECE = r"(obrigad|valeu|agradec|perfeito|entendi|combinado|show)"
SAUDACAO = r"^(oi|ola|bom dia|boa tarde|boa noite|e ai)\W*$"
PERGUNTA = r"(\?|^(qual|quais|como|quanto|quando|onde|posso|pode|tem|vcs|voces|o banco|ate que|em quanto)\b)"

NEGATIVAS = {"pessimo": 0.6, "horrivel": 0.6, "absurdo": 0.5, "ridiculo": 0.5, "palhacada": 0.6, "falta de respeito": 0.6,
             "lixo": 0.6, "ninguem resolve": 0.5, "ninguem responde": 0.5, "nunca resolve": 0.5, "cansad": 0.3, "irritad": 0.4,
             "raiva": 0.5, "vergonha": 0.4, "descaso": 0.5, "inaceitavel": 0.5, "terceira vez": 0.4, "de novo": 0.2,
             "nao pedi": 0.15, "demora": 0.2, "problema": 0.1, "reclama": 0.3, "procon": 0.5}
POSITIVAS = {"obrigad": 0.4, "otimo": 0.4, "perfeito": 0.4, "valeu": 0.3, "excelente": 0.5, "agilidade": 0.3, "resolvido": 0.3}


@dataclass
class Leitura:
    intencao: str
    confianca: float
    valor: float | None = None
    transacao_id: str | None = None
    cpf: str | None = None
    nascimento: str | None = None
    sentimento: float = 0.0
    sinais: list[str] = field(default_factory=list)


def extrair_valor(texto: str) -> float | None:
    m = re.search(r"r\$\s*([\d.]+(?:,\d{1,2})?)|([\d.]+(?:,\d{1,2})?)\s*(?:reais|conto)|\b(\d{2,6}(?:,\d{1,2})?)\b(?![./-]\d)", texto.lower())
    if not m:
        return None
    bruto = next(g for g in m.groups() if g)
    try:
        return float(bruto.replace(".", "").replace(",", "."))
    except ValueError:
        return None


def extrair_cpf(texto: str) -> str | None:
    m = re.search(r"\b(\d{3}\.?\d{3}\.?\d{3}-?\d{2})\b", texto)
    return m.group(1) if m else None


def extrair_nascimento(texto: str) -> str | None:
    m = re.search(r"\b(\d{1,2}/\d{1,2}/\d{4})\b", texto)
    return m.group(1) if m else None


def sentimento(texto: str) -> float:
    """Pontuação em [-1, 1]. Caixa alta e '!!' amplificam o negativo."""
    n = normalizar(texto)
    neg = sum(p for termo, p in NEGATIVAS.items() if termo in n)
    pos = sum(p for termo, p in POSITIVAS.items() if termo in n)
    gritos = len(re.findall(r"\b[A-ZÁÉÍÓÚÂÊÔÃÕÇ]{4,}\b", texto))
    if neg:
        neg += 0.15 * min(gritos, 2) + (0.15 if "!!" in texto or "??" in texto else 0)
    return round(max(-1.0, min(1.0, pos - neg)), 2)


def ler(texto: str) -> Leitura:
    n = normalizar(texto).strip()
    tx = re.search(r"\b(TX-\d{8}-\d{4})\b", texto, re.I)
    leitura = Leitura("desconhecida", 0.0, valor=None, transacao_id=tx.group(1).upper() if tx else None,
                      cpf=extrair_cpf(texto), nascimento=extrair_nascimento(texto), sentimento=sentimento(texto))
    sem_dados = texto
    for dado in (leitura.cpf, leitura.nascimento, leitura.transacao_id):
        if dado:
            sem_dados = re.sub(re.escape(dado), " ", sem_dados, flags=re.I)
    leitura.valor = extrair_valor(sem_dados)
    for nome, padroes in INTENCOES:
        if any(re.search(p, n) for p in padroes):
            leitura.intencao, leitura.confianca = nome, 0.92
            return leitura
    if re.search(CONFIRMA, n):
        leitura.intencao, leitura.confianca = "confirmacao", 0.95
    elif re.search(NEGA, n) or re.search(r"\bnao (precisa|quero mais)\b", n):
        leitura.intencao, leitura.confianca = "negacao", 0.95
    elif leitura.cpf or leitura.nascimento:
        leitura.intencao, leitura.confianca = "autenticacao", 0.9
    elif re.search(PERGUNTA, n):
        leitura.intencao, leitura.confianca = "politica", 0.7
    elif re.search(AGRADECE, n):
        leitura.intencao, leitura.confianca = "agradecimento", 0.9
    elif re.search(SAUDACAO, n):
        leitura.intencao, leitura.confianca = "saudacao", 0.9
    elif leitura.valor is not None:
        leitura.intencao, leitura.confianca = "valor", 0.6
    return leitura
