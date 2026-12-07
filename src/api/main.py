"""
API do agente de atendimento: API bancária fictícia + endpoints chamados pelos workflows do n8n.

    uvicorn src.api.main:app --port 8000
        http://localhost:8000/painel/   simulador (▶ Executar dispara os 8 clientes pelos webhooks do n8n)
        http://localhost:8000/docs      Swagger

Fluxo ao vivo: o simulador chama /simulador/disparar → cada mensagem dos clientes vai para o webhook
do n8n (/webhook/atendimento) → o workflow chama /agente/mensagem → se houver transbordo, chama
/transbordo/fila; as ações do atendente passam por /webhook/humano → /humano/acao. O painel
acompanha lendo /estado. Sem n8n no ar, o mesmo fluxo roda direto na API (modo "api").
"""

from __future__ import annotations

import logging
import threading
import time
from functools import lru_cache
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.atendimento import Central, acao_humana_local, calcular_kpis, carregar_cenarios, simular
from src.banco import ErroBanco
from src.config import VERSAO, Config

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("atendimento")

app = FastAPI(title="Agente de atendimento com transbordo", version=VERSAO,
              description="API bancária fictícia e etapas do agente expostas para o n8n. Dados 100% fictícios.")
_execucao = {"rodando": False, "modo": None, "inicio": None, "fim": None, "entregas_canal": 0}


@lru_cache
def central() -> Central:
    return Central(Config())


# ---------------------------------------------------------------- modelos
class Valor(BaseModel):
    valor: float = Field(gt=0)


class Bloqueio(BaseModel):
    motivo: str = "pedido do cliente"


class Mensagem(BaseModel):
    conversa_id: str
    texto: str
    msg_id: str | None = None
    canal: str = "chat"
    cliente_id: str | None = Field(None, description="cliente identificado pelo canal (ex.: número do WhatsApp)")


class ConversaRef(BaseModel):
    conversa_id: str


class AcaoHumano(BaseModel):
    conversa_id: str
    tipo: str = Field(description="assumir | mensagem | encerrar")
    atendente: str | None = None
    texto: str | None = None
    acao: dict[str, Any] | None = None
    csat: int | None = None


class Disparo(BaseModel):
    reiniciar: bool = True
    atraso_ms: int | None = None
    via_n8n: bool = True


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "versao": VERSAO, "cerebro": central().agente.cerebro.nome}


# ---------------------------------------------------------------- API bancária fictícia
def _banco(fn, *args):
    try:
        return fn(*args)
    except ErroBanco as e:
        raise HTTPException(404 if e.codigo.endswith("inexistente") else 422, {"codigo": e.codigo, "mensagem": str(e)}) from e


def _chave(chave: str | None) -> str:
    if not chave:
        raise HTTPException(400, {"codigo": "sem_idempotencia", "mensagem": "Envie o cabeçalho Idempotency-Key"})
    return chave


@app.get("/banco/clientes/{cliente_id}/saldo", tags=["banco"])
def saldo(cliente_id: str) -> dict:
    return _banco(central().agente.banco.saldo, cliente_id)


@app.get("/banco/clientes/{cliente_id}/extrato", tags=["banco"])
def extrato(cliente_id: str, limite: int = 5) -> list[dict]:
    return _banco(central().agente.banco.extrato, cliente_id, limite)


@app.get("/banco/clientes/{cliente_id}/transacoes/{transacao_id}", tags=["banco"])
def transacao(cliente_id: str, transacao_id: str) -> dict:
    return _banco(central().agente.banco.transacao, cliente_id, transacao_id)


@app.post("/banco/clientes/{cliente_id}/saques", tags=["banco"])
def saque(cliente_id: str, corpo: Valor, idempotency_key: str | None = Header(None)) -> dict:
    return _banco(central().agente.banco.saque_sem_cartao, cliente_id, corpo.valor, _chave(idempotency_key))


@app.post("/banco/clientes/{cliente_id}/depositos", tags=["banco"])
def deposito(cliente_id: str, corpo: Valor, idempotency_key: str | None = Header(None)) -> dict:
    return _banco(central().agente.banco.deposito_poupanca, cliente_id, corpo.valor, _chave(idempotency_key))


@app.post("/banco/clientes/{cliente_id}/cartao/bloqueio", tags=["banco"])
def bloqueio(cliente_id: str, corpo: Bloqueio, idempotency_key: str | None = Header(None)) -> dict:
    return _banco(central().agente.banco.bloquear_cartao, cliente_id, corpo.motivo, _chave(idempotency_key))


# ---------------------------------------------------------------- etapas chamadas pelo n8n
@app.post("/agente/mensagem", tags=["n8n"])
def agente_mensagem(m: Mensagem) -> dict:
    """Guardrails → agente (RAG + ferramentas) → resposta ou transbordo. Não enfileira: o n8n decide a rota."""
    c = central()
    if m.conversa_id not in c.conversas:
        cen = c.cenarios.get(m.conversa_id) or {"id": m.conversa_id, "titulo": "Conversa avulsa", "cliente_id": m.cliente_id or "desconhecido", "canal": m.canal}
        c.abrir(cen)
    return c.mensagem_cliente(m.conversa_id, m.texto, m.msg_id, enfileirar=False)


@app.post("/transbordo/fila", tags=["n8n"])
def transbordo_fila(ref: ConversaRef) -> dict:
    c = central()
    conversa = c.conversas.get(ref.conversa_id)
    if not conversa or not conversa.transbordo:
        raise HTTPException(404, "Conversa sem transbordo")
    return c.enfileirar(conversa)


@app.get("/transbordo/fila", tags=["n8n"])
def listar_fila() -> list[dict]:
    return central().fila


@app.get("/transbordo/sla", tags=["n8n"])
def sla() -> dict:
    """Itens aguardando atendente além do SLA da prioridade (o monitor do n8n alerta)."""
    agora = time.time()
    atrasados = [f for f in central().fila if f["status"] == "aguardando" and agora - f["entrou_em"] > f["sla_min"] * 60]
    return {"aguardando": sum(f["status"] == "aguardando" for f in central().fila), "alertas_novos": atrasados}


@app.post("/humano/acao", tags=["n8n"])
def humano_acao(a: AcaoHumano) -> dict:
    c = central()
    if a.conversa_id not in c.conversas:
        raise HTTPException(404, "Conversa não encontrada")
    acao_humana_local(c)(a.conversa_id, a.model_dump())
    return {"ok": True, "status": c.conversas[a.conversa_id].status}


@app.post("/canal/enviar", tags=["n8n"])
def canal_enviar(corpo: dict[str, Any]) -> dict:
    """Entrega da resposta no canal (WhatsApp/chat). Na demo só contabiliza."""
    _execucao["entregas_canal"] += len(corpo.get("respostas") or [])
    return {"entregue": True}


# ---------------------------------------------------------------- simulador
def _n8n_disponivel(cfg: Config) -> bool:
    try:
        return httpx.get(cfg.n8n_webhook_base.replace("/webhook", "/healthz"), timeout=2).status_code == 200
    except httpx.HTTPError:
        return False


def _rodar(disparo: Disparo) -> None:
    c, cfg = central(), central().cfg
    atraso = cfg.atraso_demo_ms if disparo.atraso_ms is None else disparo.atraso_ms
    cenarios = carregar_cenarios(cfg)
    via_n8n = disparo.via_n8n and _n8n_disponivel(cfg)
    _execucao.update(rodando=True, modo="n8n" if via_n8n else "api", inicio=time.time(), fim=None)
    try:
        if via_n8n:
            cliente_http = httpx.Client(timeout=60)

            def enviar_cliente(cid: str, texto: str, msg_id: str):
                s = c.cenarios[cid]
                cliente_http.post(f"{cfg.n8n_webhook_base}/atendimento",
                                  json={"conversa_id": cid, "texto": texto, "msg_id": msg_id, "canal": s["canal"], "cliente_id": s["cliente_id"]}).raise_for_status()

            def enviar_humano(cid: str, corpo: dict):
                cliente_http.post(f"{cfg.n8n_webhook_base}/humano", json={"conversa_id": cid, **corpo}).raise_for_status()

            simular(c, cenarios, enviar_cliente, enviar_humano, atraso)
        else:
            simular(c, cenarios, atraso_ms=atraso)
    except Exception:  # noqa: BLE001
        log.exception("Falha na simulação")
    finally:
        _execucao.update(rodando=False, fim=time.time())


@app.post("/simulador/disparar", tags=["simulador"])
def disparar(d: Disparo | None = None) -> dict:
    d = d or Disparo()
    if _execucao["rodando"]:
        raise HTTPException(409, "Simulação já em andamento")
    if d.reiniciar:
        central().reiniciar()
    for s in carregar_cenarios(central().cfg):  # registra os cenários para o n8n abrir as conversas certas
        central().cenarios[s["id"]] = s
    _execucao["rodando"] = True
    threading.Thread(target=_rodar, args=(d,), daemon=True).start()
    return {"iniciado": True, "via_n8n": d.via_n8n and _n8n_disponivel(central().cfg)}


@app.post("/demo/reiniciar", tags=["simulador"])
def reiniciar() -> dict:
    central().reiniciar()
    return {"ok": True}


@app.get("/estado", tags=["simulador"])
def estado() -> dict:
    e = central().estado()
    return {**e, "kpis": calcular_kpis(e), "execucao": dict(_execucao)}


app.mount("/painel", StaticFiles(directory=str(Config().pasta_docs), html=True), name="painel")


@app.get("/", include_in_schema=False)
def raiz():
    return RedirectResponse("/painel/")
