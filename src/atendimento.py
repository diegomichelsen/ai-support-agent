"""
Simulação da central de atendimento: 8 clientes fictícios conversando em paralelo com o agente.

    python -m src.atendimento                # roda a simulação, avalia, gera relatório e publica o painel
    python -m src.atendimento --sem-envio    # não tenta Slack/n8n (tudo simulado)

Etapas:
    1. Leitura e validação: clientes (API bancária fictícia), base de políticas (RAG), cenários
    2. Atendimento: 8 conversas em paralelo; cada mensagem passa por guardrails → agente → ferramentas
    3. Transbordo: fila humana com resumo, motivo e dados; o atendente simulado assume e responde
    4. Avaliação automática: casos de data/avaliacao.json (resolução, transbordo, alucinação, guardrails)
    5. Entrega: relatório Excel, alerta de prioridade (Slack), log estruturado e painel

Arquivos gerados:
    output/atendimentos.xlsx · output/auditoria.jsonl · output/execucao.log
    docs/resultado.json (e o mesmo JSON embutido em docs/index.html)
"""

from __future__ import annotations

import argparse
import json
import logging
import platform
import re
import statistics
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from src.agente import Agente, Conversa
from src.avaliacao import avaliar
from src.config import VERSAO, Config
from src.observabilidade import Execucao, LogEstruturado, enviar_alerta

log = logging.getLogger("atendimento")
COLUNAS_CENARIO = {"id", "titulo", "cliente_id", "canal", "mensagens", "esperado", "csat"}


# ---------------------------------------------------------------- 1. leitura e validação
def carregar_cenarios(cfg: Config, ex: Execucao | None = None) -> list[dict]:
    brutos = json.loads((cfg.pasta_dados / "cenarios.json").read_text(encoding="utf-8"))
    validos = []
    for s in brutos:
        faltam = COLUNAS_CENARIO - set(s)
        if faltam or not s.get("mensagens"):
            msg = f"Cenário {s.get('id', '?')} descartado: faltam {sorted(faltam) or ['mensagens']}"
            ex.evento(msg, "WARNING") if ex else log.warning(msg)
            continue
        validos.append(s)
    return validos


# ---------------------------------------------------------------- 2-3. central (usada pela simulação e pela API)
class Central:
    """Guarda as conversas e expõe as ações do canal, do agente e do atendente humano."""

    def __init__(self, cfg: Config | None = None, agente: Agente | None = None, auditoria: LogEstruturado | None = None):
        self.cfg = cfg or Config()
        self.agente = agente or Agente(self.cfg)
        self.auditoria = auditoria
        self.conversas: dict[str, Conversa] = {}
        self.cenarios: dict[str, dict] = {}
        self.fila: list[dict] = []
        self.alertas: list[dict] = []
        self._lock = threading.Lock()

    def reiniciar(self) -> None:
        with self._lock:
            self.agente.banco.reiniciar()
            self.conversas.clear()
            self.fila.clear()
            self.alertas.clear()

    def abrir(self, cenario: dict) -> Conversa:
        c = Conversa(cenario["id"], cenario["cliente_id"], cenario["canal"], cenario["titulo"])
        with self._lock:
            self.conversas[c.id] = c
            self.cenarios[c.id] = cenario
        return c

    def _auditar(self, c: Conversa, desde: int) -> None:
        if self.auditoria:
            for ev in c.eventos[desde:]:
                self.auditoria(c.id, ev)

    def mensagem_cliente(self, conversa_id: str, texto: str, msg_id: str | None = None, enfileirar: bool = True) -> dict:
        c = self.conversas[conversa_id]
        n = len(c.eventos)
        respostas = self.agente.responder(c, texto, msg_id)
        self._auditar(c, n)
        if enfileirar and c.status == "transbordo":
            self.enfileirar(c)
        return {"conversa_id": c.id, "respostas": respostas, "status": c.status, "transbordo": c.transbordo}

    def enfileirar(self, c: Conversa) -> dict:
        """Coloca a conversa na fila humana (idempotente) e alerta quando a prioridade é alta."""
        with self._lock:
            existente = next((f for f in self.fila if f["conversa_id"] == c.id), None)
            if existente:
                return existente
            item = {"conversa_id": c.id, **c.transbordo, "status": "aguardando", "entrou_em": time.time()}
            self.fila.append(item)
        if c.transbordo["prioridade"] == "alta":
            canal = enviar_alerta(f"Transbordo prioritário ({c.transbordo['fila']}) · {c.transbordo['resumo']}", self.cfg.slack_webhook_url)
            self.alertas.append({"conversa_id": c.id, "canal": canal, "fila": c.transbordo["fila"]})
        return item

    def assumir(self, conversa_id: str, atendente: str) -> None:
        c = self.conversas[conversa_id]
        n = len(c.eventos)
        self.agente.humano_assume(c, atendente)
        for f in self.fila:
            if f["conversa_id"] == conversa_id:
                f["status"], f["atendente"] = "em atendimento", atendente
        self._auditar(c, n)

    def mensagem_humano(self, conversa_id: str, texto: str, acao: dict | None = None) -> None:
        c = self.conversas[conversa_id]
        n = len(c.eventos)
        self.agente.humano_responde(c, texto, acao)
        self._auditar(c, n)

    def encerrar(self, conversa_id: str, csat: int | None) -> None:
        c = self.conversas[conversa_id]
        n = len(c.eventos)
        self.agente.encerrar(c, csat)
        for f in self.fila:
            if f["conversa_id"] == conversa_id:
                f["status"] = "resolvido"
        self._auditar(c, n)

    def estado(self) -> dict:
        clientes = self.agente.banco.clientes
        conversas = []
        for c in list(self.conversas.values()):
            r = c.resumo()
            cli = clientes.get(c.cliente_canal, {})
            r["cliente"] = cli.get("nome", c.cliente_canal)
            r["cenario"] = c.titulo
            conversas.append(r)
        return {"conversas": conversas, "fila": list(self.fila), "alertas": list(self.alertas)}


def rodar_cenario(central: Central, s: dict, enviar_cliente: Callable, enviar_humano: Callable, atraso_ms: int = 0, inicio_ms: int = 0) -> None:
    pausa = lambda fator=1.0: time.sleep(atraso_ms * fator / 1000) if atraso_ms else None
    if inicio_ms:
        time.sleep(inicio_ms / 1000)
    c = central.abrir(s)
    anterior = None
    for i, m in enumerate(s["mensagens"]):
        mid = anterior if m.get("reenvio") else f"{s['id']}-{i + 1}"
        anterior = mid
        pausa(0.4 if m.get("reenvio") else 1.0)
        enviar_cliente(s["id"], m["texto"], mid)
        if c.status != "bot":
            break
    if c.status == "transbordo" and s.get("humano"):
        h = s["humano"]
        pausa(1.2)
        enviar_humano(s["id"], {"tipo": "assumir", "atendente": h["agente"]})
        for m in h["mensagens"]:
            pausa(1.1)
            enviar_humano(s["id"], {"tipo": "mensagem", "texto": m["texto"], "acao": m.get("acao")})
        for i, texto in enumerate(h.get("cliente", [])):
            pausa(1.0)
            enviar_cliente(s["id"], texto, f"{s['id']}-h{i + 1}")
    pausa(0.6)
    enviar_humano(s["id"], {"tipo": "encerrar", "csat": s.get("csat")})


def acao_humana_local(central: Central) -> Callable:
    def enviar(conversa_id: str, corpo: dict) -> None:
        if corpo["tipo"] == "assumir":
            central.assumir(conversa_id, corpo["atendente"])
        elif corpo["tipo"] == "mensagem":
            central.mensagem_humano(conversa_id, corpo["texto"], corpo.get("acao"))
        else:
            central.encerrar(conversa_id, corpo.get("csat"))
    return enviar


def simular(central: Central, cenarios: list[dict], enviar_cliente: Callable | None = None, enviar_humano: Callable | None = None,
            atraso_ms: int = 0) -> None:
    """Os clientes conversam em paralelo (uma thread por cliente)."""
    enviar_cliente = enviar_cliente or central.mensagem_cliente
    enviar_humano = enviar_humano or acao_humana_local(central)
    with ThreadPoolExecutor(max_workers=max(len(cenarios), 1)) as pool:
        futuros = [pool.submit(rodar_cenario, central, s, enviar_cliente, enviar_humano, atraso_ms, i * atraso_ms // 4)
                   for i, s in enumerate(cenarios)]
        for f in futuros:
            f.result()


# ---------------------------------------------------------------- métricas
def calcular_kpis(estado: dict) -> dict:
    conversas = estado["conversas"]
    tempos = [ev["ms"] for c in conversas for ev in c["eventos"] if ev["tipo"] == "agente" and "ms" in ev]
    ferramentas = [ev for c in conversas for ev in c["eventos"] if ev["tipo"] == "ferramenta"]
    resolvidas_bot = [c for c in conversas if c["status"] == "resolvida"]
    transbordos = [c for c in conversas if c["transbordo"]]
    csats = [c["csat"] for c in conversas if c["csat"]]
    return {
        "conversas": len(conversas),
        "mensagens_cliente": sum(1 for c in conversas for ev in c["eventos"] if ev["tipo"] == "cliente"),
        "resolucao_automatica": round(len(resolvidas_bot) / max(len(conversas), 1), 3),
        "resolvidas_bot": len(resolvidas_bot),
        "transbordos": len(transbordos),
        "transbordos_prioritarios": sum(1 for c in transbordos if c["transbordo"]["prioridade"] == "alta"),
        "tempo_resposta_ms": round(statistics.mean(tempos), 2) if tempos else 0,
        "tempo_resposta_p95_ms": round(sorted(tempos)[max(0, int(len(tempos) * 0.95) - 1)], 2) if tempos else 0,
        "csat_medio": round(statistics.mean(csats) + 1e-9, 2) if csats else None,  # meio para cima, como no painel
        "ferramentas_chamadas": len(ferramentas),
        "escritas_executadas": sum(1 for f in ferramentas if f["ferramenta"] in ("solicitar_saque", "depositar_da_poupanca", "bloquear_cartao", "estornar_tarifa")
                                   and f["ok"] and not (f.get("resultado") or {}).get("repetida")),
        "guardrails_acionados": sum(1 for c in conversas for ev in c["eventos"] if ev["tipo"] == "guardrail"),
        "duplicatas_barradas": sum(1 for c in conversas for ev in c["eventos"] if ev["tipo"] == "guardrail" and ev.get("regra") == "idempotencia_mensagem"),
    }


# ---------------------------------------------------------------- 5. entrega
def gerar_excel(estado: dict, avaliacao: dict, destino: Path) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    abas = {
        "Conversas": (["Conversa", "Cenário", "Cliente", "Canal", "Status", "Motivo transbordo", "Prioridade", "Fila", "Atendente", "CSAT", "Resumo para o humano"],
                      [[c["id"], c["cenario"], c["cliente"], c["canal"], c["status"], (c["transbordo"] or {}).get("motivo_label", ""),
                        (c["transbordo"] or {}).get("prioridade", ""), (c["transbordo"] or {}).get("fila", ""), c["atendente"] or "", c["csat"] or "",
                        (c["transbordo"] or {}).get("resumo", "")] for c in estado["conversas"]]),
        "Avaliação": (["Caso", "Grupo", "Esperado", "Obtido", "Motivo esperado", "Motivo obtido", "Aprovado", "Falhas"],
                      [[r["id"], r["grupo"], r["esperado"], r["obtido"], r["motivo_esperado"] or "", r["motivo_obtido"] or "", "sim" if r["aprovado"] else "não",
                        "; ".join(r["falhas"])] for r in avaliacao["casos"]]),
    }
    wb.remove(wb.active)
    for nome, (cab, linhas) in abas.items():
        ws = wb.create_sheet(nome)
        ws.append(cab)
        for linha in linhas:
            ws.append(linha)
        for cel in ws[1]:
            cel.font, cel.fill = Font(bold=True, color="FFFFFF"), PatternFill("solid", fgColor="5B35E0")
        ws.freeze_panes = "A2"
        for col in ws.columns:
            ws.column_dimensions[col[0].column_letter].width = min(60, max(len(str(c.value or "")) for c in col) + 2)
    destino.parent.mkdir(parents=True, exist_ok=True)
    wb.save(destino)
    return destino


def publicar_painel(payload: dict, pasta_docs: Path) -> None:
    pasta_docs.mkdir(parents=True, exist_ok=True)
    texto = json.dumps(payload, ensure_ascii=False, indent=1, default=str)
    (pasta_docs / "resultado.json").write_text(texto + "\n", encoding="utf-8")
    index = pasta_docs / "index.html"
    if index.exists():
        html = index.read_text(encoding="utf-8")
        seguro = texto.replace("</", "<\\/")
        embutido = f'<!--DATA_START--><script id="dados" type="application/json">{seguro}</script><!--DATA_END-->'
        html = re.sub(r"<!--DATA_START-->.*?<!--DATA_END-->", lambda _: embutido, html, flags=re.S)
        index.write_text(html, encoding="utf-8")


# ---------------------------------------------------------------- orquestração
def executar(cfg: Config | None = None, sem_envio: bool = False) -> dict:
    cfg = cfg or Config()
    if sem_envio:
        cfg = Config(**{**cfg.__dict__, "slack_webhook_url": ""})
    ex = Execucao()
    auditoria = LogEstruturado(cfg.pasta_saida / "auditoria.jsonl")
    with ex.etapa("leitura"):
        central = Central(cfg, auditoria=auditoria)
        cenarios = carregar_cenarios(cfg, ex)
        b = central.agente.banco
        ex.evento(f"API bancária fictícia: {len(b.clientes)} clientes, {sum(len(c['transacoes']) for c in b.clientes.values())} transações")
        ex.evento(f"Base de políticas (RAG): {len({t.fonte for t in central.agente.base.trechos})} arquivos, {len(central.agente.base.trechos)} trechos indexados")
        ex.evento(f"{len(cenarios)} clientes na fila de simulação · cérebro {central.agente.cerebro.nome}")
    with ex.etapa("atendimento"):
        simular(central, cenarios, atraso_ms=cfg.atraso_demo_ms)
        estado = central.estado()
        for c in estado["conversas"]:
            t = c["transbordo"]
            ex.evento(f"{c['id']} {c['cliente']}: {c['status']}" + (f" · transbordo {t['motivo']} → {t['fila']} ({t['prioridade']})" if t else ""),
                      "WARNING" if t and t["prioridade"] == "alta" else "INFO")
    with ex.etapa("avaliacao"):
        avaliacao = avaliar(cfg)
        m = avaliacao["metricas"]
        ex.evento(f"Avaliação: {m['aprovados']}/{m['casos']} casos · resolução {m['taxa_resolucao']:.0%} · transbordo {m['acerto_transbordo']:.0%} · "
                  f"alucinação {m['alucinacao']:.0%} · guardrails {m['guardrails']:.0%}", "INFO" if avaliacao["aprovado"] else "ERROR")
    with ex.etapa("entrega"):
        kpis = calcular_kpis(estado)
        xlsx = gerar_excel(estado, avaliacao, cfg.pasta_saida / "atendimentos.xlsx")
        ex.evento(f"Relatório Excel: {xlsx.name} ({len(estado['conversas'])} conversas)")
        for a in central.alertas:
            ex.evento(f"Alerta de transbordo prioritário ({a['fila']}) · {a['canal']}", "WARNING")
        ex.evento(f"Fila humana: {len(central.fila)} transbordos com resumo, motivo e dados coletados")
    entregas = [
        {"nome": "Fila de transbordo (n8n → helpdesk)", "destino": "webhook /transbordo", "itens": len(central.fila), "modo": "simulado"},
        {"nome": "Alerta de prioridade (Slack)", "destino": "#prevencao-fraudes", "itens": len(central.alertas),
         "modo": central.alertas[0]["canal"] if central.alertas else "simulado"},
        {"nome": "Relatório de atendimentos (Excel)", "destino": "output/atendimentos.xlsx", "itens": len(estado["conversas"]), "modo": "arquivo"},
        {"nome": "Trilha de auditoria (JSON por linha)", "destino": "output/auditoria.jsonl", "itens": sum(len(c["eventos"]) for c in estado["conversas"]), "modo": "arquivo"},
    ]
    motivos = Counter(c["transbordo"]["motivo_label"] for c in estado["conversas"] if c["transbordo"])
    payload = {
        "meta": {"gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"), "versao": VERSAO, "ambiente": cfg.ambiente,
                 "python": platform.python_version(), "duracao_ms": ex.duracao_ms, "cerebro": central.agente.cerebro.nome,
                 "parametros": {"limite_operacao": cfg.limite_operacao, "max_passos": cfg.max_passos, "max_falhas": cfg.max_falhas,
                                "limiar_sentimento": cfg.limiar_sentimento, "limiar_rag": cfg.limiar_rag}},
        "fontes": [
            {"nome": "Canais (webhook n8n)", "detalhe": "chat do app, site e WhatsApp", "registros": kpis["mensagens_cliente"], "unidade": "mensagens"},
            {"nome": "API bancária fictícia (FastAPI)", "detalhe": "saldo, extrato, saque, depósito, status, cartão", "registros": len(b.clientes), "unidade": "clientes"},
            {"nome": "Base de políticas e FAQ (RAG)", "detalhe": ", ".join(sorted({t.fonte for t in central.agente.base.trechos})),
             "registros": len(central.agente.base.trechos), "unidade": "trechos"},
            {"nome": "Casos de avaliação", "detalhe": "data/avaliacao.json", "registros": avaliacao["metricas"]["casos"], "unidade": "casos"},
        ],
        "kpis": kpis,
        "distribuicao": {"status": dict(Counter(c["status"] for c in estado["conversas"])), "motivos_transbordo": dict(motivos),
                         "ferramentas": dict(Counter(ev["ferramenta"] for c in estado["conversas"] for ev in c["eventos"] if ev["tipo"] == "ferramenta"))},
        "conversas": estado["conversas"],
        "fila": estado["fila"],
        "avaliacao": avaliacao,
        "etapas": ex.etapas,
        "entregas": entregas,
        "eventos": ex.eventos,
    }
    publicar_painel(payload, cfg.pasta_docs)
    log.info("Painel publicado: %s", cfg.pasta_docs / "resultado.json")
    return payload


def main() -> int:
    ap = argparse.ArgumentParser(description="Simulação da central de atendimento com agente e transbordo")
    ap.add_argument("--sem-envio", action="store_true", help="não envia alertas reais (Slack)")
    args = ap.parse_args()
    cfg = Config()
    cfg.pasta_saida.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s %(message)s", datefmt="%H:%M:%S",
                        handlers=[logging.StreamHandler(), logging.FileHandler(cfg.pasta_saida / "execucao.log", mode="w", encoding="utf-8")])
    try:
        p = executar(cfg, sem_envio=args.sem_envio)
    except Exception:
        log.exception("Falha na execução")
        return 1
    k = p["kpis"]
    log.info("Resolução automática %.0f%% · %d transbordos · tempo médio de resposta %.1f ms · CSAT %.1f",
             k["resolucao_automatica"] * 100, k["transbordos"], k["tempo_resposta_ms"], k["csat_medio"] or 0)
    return 0


if __name__ == "__main__":
    sys.exit(main())

