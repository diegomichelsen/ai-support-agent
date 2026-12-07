"""
Observabilidade: execução cronometrada por etapa, log de eventos e log estruturado (JSON por linha).

- `Execucao.evento()` registra mensagens com tempo relativo e etapa (vão para o painel e para o log).
- `with ex.etapa("nome")` mede a duração de cada etapa em ms.
- `LogEstruturado` grava output/auditoria.jsonl (um evento de conversa por linha, dados mascarados),
  pronto para Loki/Datadog/CloudWatch.
- `enviar_alerta()` manda para o Slack quando SLACK_WEBHOOK_URL existe; sem ela o envio é simulado.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from contextlib import contextmanager
from pathlib import Path

log = logging.getLogger("atendimento")


class Execucao:
    def __init__(self):
        self.inicio = time.perf_counter()
        self.etapas: list[dict] = []
        self.eventos: list[dict] = []
        self._etapa_atual = "início"
        self._lock = threading.Lock()

    def evento(self, mensagem: str, nivel: str = "INFO") -> None:
        with self._lock:
            self.eventos.append({"t": round((time.perf_counter() - self.inicio) * 1000), "etapa": self._etapa_atual, "nivel": nivel, "msg": mensagem})
        log.log(getattr(logging, nivel, logging.INFO), "[%s] %s", self._etapa_atual, mensagem)

    @contextmanager
    def etapa(self, nome: str):
        anterior, self._etapa_atual = self._etapa_atual, nome
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.etapas.append({"etapa": nome, "ms": round((time.perf_counter() - t0) * 1000, 1)})
            self._etapa_atual = anterior

    @property
    def duracao_ms(self) -> int:
        return round((time.perf_counter() - self.inicio) * 1000)


class LogEstruturado:
    def __init__(self, caminho: Path):
        self.caminho = caminho
        caminho.parent.mkdir(parents=True, exist_ok=True)
        caminho.write_text("", encoding="utf-8")
        self._lock = threading.Lock()

    def __call__(self, conversa_id: str, evento: dict) -> None:
        linha = json.dumps({"conversa": conversa_id, **evento}, ensure_ascii=False, default=str)
        with self._lock, self.caminho.open("a", encoding="utf-8") as f:
            f.write(linha + "\n")


def enviar_alerta(mensagem: str, slack_webhook_url: str) -> str:
    """Retorna 'slack' quando enviado ou 'simulado' quando não há webhook (ou ele falhou)."""
    if not slack_webhook_url:
        return "simulado"
    try:
        import httpx

        httpx.post(slack_webhook_url, json={"text": f":rotating_light: Atendimento · {mensagem}"}, timeout=10).raise_for_status()
        return "slack"
    except Exception as erro:  # noqa: BLE001
        log.warning("Falha ao enviar alerta ao Slack (%s): registrado como simulado", erro)
        return "simulado"
