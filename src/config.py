"""Configuração 12-factor: tudo vem de variável de ambiente, com padrão seguro para a demo."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

VERSAO = "1.0.0"
RAIZ = Path(__file__).resolve().parent.parent


def _float(nome: str, padrao: float) -> float:
    try:
        return float(os.getenv(nome, padrao))
    except ValueError:
        return padrao


@dataclass(frozen=True)
class Config:
    """Parâmetros do agente. Caminhos relativos partem da raiz do repositório."""

    pasta_dados: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DADOS", RAIZ / "data")))
    pasta_saida: Path = field(default_factory=lambda: Path(os.getenv("PASTA_SAIDA", RAIZ / "output")))
    pasta_docs: Path = field(default_factory=lambda: Path(os.getenv("PASTA_DOCS", RAIZ / "docs")))
    # Alçada do agente: escritas acima deste valor não são feitas pelo bot.
    limite_operacao: float = field(default_factory=lambda: _float("LIMITE_OPERACAO_AGENTE", 1000))
    # Guardrails e transbordo
    max_passos: int = field(default_factory=lambda: int(_float("MAX_PASSOS_POR_TURNO", 6)))
    max_falhas: int = field(default_factory=lambda: int(_float("MAX_FALHAS", 2)))
    limiar_sentimento: float = field(default_factory=lambda: _float("LIMIAR_SENTIMENTO", -0.6))
    limiar_rag: float = field(default_factory=lambda: _float("LIMIAR_RAG", 3.0))
    rag_top_k: int = field(default_factory=lambda: int(_float("RAG_TOP_K", 3)))
    # Gate da avaliação automática (CI falha abaixo disso)
    min_resolucao: float = field(default_factory=lambda: _float("MIN_RESOLUCAO", 0.90))
    min_acerto_transbordo: float = field(default_factory=lambda: _float("MIN_ACERTO_TRANSBORDO", 0.95))
    max_alucinacao: float = field(default_factory=lambda: _float("MAX_ALUCINACAO", 0.0))
    # Integrações
    ambiente: str = field(default_factory=lambda: os.getenv("AMBIENTE", "local"))
    n8n_webhook_base: str = field(default_factory=lambda: os.getenv("N8N_WEBHOOK_BASE", "http://localhost:5678/webhook"))
    slack_webhook_url: str = field(default_factory=lambda: os.getenv("SLACK_WEBHOOK_URL", ""))
    atraso_demo_ms: int = field(default_factory=lambda: int(_float("DEMO_ATRASO_MS", 0)))

    @property
    def pasta_base(self) -> Path:
        return self.pasta_dados / "base_conhecimento"
