"""
Agente de atendimento bancário com transbordo para humano.

Cada mensagem do cliente passa por uma camada de política (código, não prompt) antes do "cérebro":

    idempotência da mensagem → anti prompt injection → tema sensível (fraude/contestação)
    → sentimento → pedido de humano → fora de escopo → confirmação de escrita pendente
    → cérebro (determinístico por padrão; Claude com ANTHROPIC_API_KEY) → ferramentas (executor com guardrails)

Tudo o que acontece vira um evento da conversa (pensamento, ferramenta, resposta, guardrail,
transbordo), que alimenta o painel e a trilha de auditoria.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

from src.banco import Banco, brl
from src.config import Config
from src.ferramentas import Executor
from src.guardrails import ContadorPassos, LimitePassos, detectar_injecao, mascarar, mascarar_obj
from src.nlu import Leitura, ler
from src.rag import BaseConhecimento
from src.transbordo import pacote

log = logging.getLogger("atendimento")

OPERACOES = {"saldo", "extrato", "status_transacao", "saque", "deposito", "bloquear_cartao"}
APRESENTACAO = "Posso ajudar com saldo, extrato, status de transação, Pix/TED, saque sem cartão, depósito da poupança e bloqueio de cartão."


@dataclass
class Conversa:
    id: str
    cliente_canal: str
    canal: str
    titulo: str = ""
    cliente_id: str | None = None
    autenticado: bool = False
    status: str = "bot"  # bot | transbordo | humano | resolvida | resolvida_humano
    pendente: dict | None = None
    seq_pendencia: int = 0
    intencao_pendente: dict | None = None
    ultima_operacao: str | None = None
    cpf_parcial: str | None = None
    falhas: int = 0
    falhas_auth: int = 0
    neg_seguidos: int = 0
    oferta_humano: bool = False
    transbordo: dict | None = None
    atendente: str | None = None
    csat: int | None = None
    intencoes: list[str] = field(default_factory=list)
    textos_cliente: list[str] = field(default_factory=list)
    valores: list[float] = field(default_factory=list)
    transacoes: list[str] = field(default_factory=list)
    operacoes: list[str] = field(default_factory=list)
    sentimentos: list[float] = field(default_factory=list)
    tempos_resposta_ms: list[float] = field(default_factory=list)
    msgs_vistas: set = field(default_factory=set)
    eventos: list[dict] = field(default_factory=list)
    historico_llm: list = field(default_factory=list)
    inicio: float = field(default_factory=time.perf_counter)

    def evento(self, tipo: str, **dados) -> dict:
        ev = {"t": round((time.perf_counter() - self.inicio) * 1000, 1), "tipo": tipo, **mascarar_obj(dados)}
        self.eventos.append(ev)
        return ev

    def resumo(self) -> dict:
        return {"id": self.id, "titulo": self.titulo, "canal": self.canal, "cliente_id": self.cliente_id or self.cliente_canal,
                "autenticado": self.autenticado, "status": self.status, "transbordo": self.transbordo, "atendente": self.atendente,
                "csat": self.csat, "turnos": len(self.textos_cliente), "operacoes": self.operacoes,
                "tempo_resposta_ms": round(sum(self.tempos_resposta_ms) / len(self.tempos_resposta_ms), 2) if self.tempos_resposta_ms else None,
                "eventos": self.eventos}


class CerebroDeterministico:
    """Conduz a conversa com regras explícitas: reprodutível, sem custo e sem credenciais."""

    nome = "deterministico"

    def __init__(self, agente: Agente):
        self.a = agente

    # ------------------------------------------------------------ utilidades
    def _ferramenta(self, c: Conversa, nome: str, args: dict, contador: ContadorPassos) -> dict:
        r = self.a.executor.executar(c, nome, args, contador)
        c.evento("ferramenta", ferramenta=nome, args=args, ok=r["ok"], resultado=r.get("resultado", r.get("mensagem")), erro=r.get("erro"))
        return r

    def _nome(self, c: Conversa) -> str:
        cli = self.a.banco.clientes.get(c.cliente_id or "")
        return cli["nome"].split()[0] if (cli and c.autenticado) else ""

    def _pedir_auth(self, c: Conversa, leitura: Leitura) -> str:
        c.intencao_pendente = {"intencao": leitura.intencao, "valor": leitura.valor, "transacao_id": leitura.transacao_id}
        c.evento("pensamento", texto=f"'{leitura.intencao}' acessa dados da conta: preciso autenticar antes (guardrail)")
        return "Para sua segurança, preciso confirmar sua identidade. Me informe seu CPF e sua data de nascimento (dd/mm/aaaa)."

    # ------------------------------------------------------------ turno
    def turno(self, c: Conversa, texto: str, leitura: Leitura, contador: ContadorPassos) -> list[str]:
        respostas: list[str] = []
        intencao = leitura.intencao

        # Confirmação de escrita pendente
        if c.pendente:
            if intencao == "confirmacao":
                c.pendente["confirmado"] = True
                c.evento("pensamento", texto=f"Cliente confirmou explicitamente a pendência {c.pendente['id']}: executo com chave de idempotência")
                return [self._executar_pendente(c, contador)]
            if intencao == "negacao":
                c.evento("pensamento", texto=f"Cliente recusou a pendência {c.pendente['id']}: cancelo sem executar")
                c.pendente = None
                return ["Tudo bem, não fiz nada. Posso ajudar em algo mais?"]
            c.evento("pensamento", texto="Mensagem não confirma nem recusa: descarto a pendência por segurança")
            c.pendente = None

        # Dados de autenticação (podem vir junto com um pedido)
        if leitura.cpf or leitura.nascimento or (c.cpf_parcial and leitura.nascimento):
            cpf = leitura.cpf or c.cpf_parcial
            if cpf and leitura.nascimento:
                r = self._ferramenta(c, "verificar_identidade", {"cpf": cpf, "nascimento": leitura.nascimento}, contador)
                c.cpf_parcial = None
                if not r["ok"]:
                    c.falhas_auth += 1
                    c.falhas += 1
                    if c.falhas_auth >= self.a.cfg.max_falhas:
                        return self.a.transbordar(c, "falha_repetida")
                    return ["Os dados não conferem. Confira o CPF e a data de nascimento (dd/mm/aaaa) e me envie de novo."]
                respostas.append(f"Pronto, {self._nome(c)}, identidade confirmada.")
                if intencao not in OPERACOES and c.intencao_pendente:
                    pend, c.intencao_pendente = c.intencao_pendente, None
                    leitura = Leitura(pend["intencao"], 0.9, valor=pend["valor"], transacao_id=pend["transacao_id"])
                    intencao = leitura.intencao
                    c.evento("pensamento", texto=f"Retomo o pedido anterior: {intencao}")
                elif intencao not in OPERACOES:
                    return [respostas[0] + " Como posso ajudar?"]
            else:
                c.cpf_parcial = cpf
                if intencao in OPERACOES:
                    c.intencao_pendente = {"intencao": intencao, "valor": leitura.valor, "transacao_id": leitura.transacao_id}
                return ["Obrigado. Para concluir a verificação, me informe também sua data de nascimento (dd/mm/aaaa)."]

        # Valor solto continua a última operação de escrita (ex.: "então faz R$ 800")
        if intencao == "valor" and c.ultima_operacao in ("saque", "deposito"):
            intencao = c.ultima_operacao
            c.evento("pensamento", texto=f"Valor {brl(leitura.valor)} sem verbo: continuo a operação anterior ({intencao})")

        if intencao in OPERACOES:
            if not c.autenticado:
                return respostas + [self._pedir_auth(c, leitura)]
            return respostas + [self._operacao(c, intencao, leitura, contador)]

        if intencao == "politica":
            r = self._ferramenta(c, "buscar_politicas", {"pergunta": texto}, contador)
            res = r.get("resultado") or {}
            if res.get("encontrou"):
                c.evento("pensamento", texto=f"Resposta extraída de {res['fontes'][0]} (score {res['score']}); cito a fonte")
                c.falhas = 0
                return [f"{res['resposta']}\n\nFonte: {res['fontes'][0]}"]
            c.evento("pensamento", texto=f"Nada relevante na base (melhor score {res.get('score', 0)}): não invento, ofereço um especialista")
            c.oferta_humano = True
            return ["Não encontrei essa informação nas nossas políticas e prefiro não chutar. Quer que eu te passe para um especialista?"]

        if intencao == "confirmacao" and c.oferta_humano:
            return self.a.transbordar(c, "baixa_confianca")
        if intencao in ("negacao", "agradecimento", "confirmacao"):
            c.oferta_humano = False
            nome = self._nome(c)
            if intencao == "agradecimento":
                return [f"Por nada{', ' + nome if nome else ''}! Se precisar, é só chamar."]
            return ["Combinado! Posso ajudar em algo mais?"]
        if intencao == "saudacao":
            return ["Oi! Eu sou a Íris, assistente virtual do Banco Exemplo. " + APRESENTACAO]

        c.falhas += 1
        c.evento("pensamento", texto=f"Não entendi a mensagem (tentativa {c.falhas} de {self.a.cfg.max_falhas})")
        if c.falhas >= self.a.cfg.max_falhas:
            return self.a.transbordar(c, "falha_repetida")
        return ["Não entendi bem. Pode reformular? " + APRESENTACAO]

    # ------------------------------------------------------------ operações
    def _operacao(self, c: Conversa, intencao: str, leitura: Leitura, contador: ContadorPassos) -> str:
        c.intencao_pendente = None
        if intencao == "saldo":
            r = self._ferramenta(c, "consultar_saldo", {}, contador)["resultado"]
            return f"Seu saldo em conta corrente é {brl(r['saldo'])}. Na poupança você tem {brl(r['poupanca'])}."
        if intencao == "extrato":
            itens = self._ferramenta(c, "consultar_extrato", {"limite": 5}, contador)["resultado"]
            linhas = [f"• {t['data'][8:10]}/{t['data'][5:7]} · {t['descricao']} · {brl(t['valor'])}" + (f" ({t['status']})" if t["status"] != "concluida" else "")
                      for t in itens]
            return "Seus últimos lançamentos:\n" + "\n".join(linhas)
        if intencao == "status_transacao":
            if not leitura.transacao_id:
                return "Qual o código da transação? Ele aparece no extrato, no formato TX-AAAAMMDD-0000."
            c.transacoes.append(leitura.transacao_id)
            r = self._ferramenta(c, "status_transacao", {"transacao_id": leitura.transacao_id}, contador)
            if not r["ok"]:
                return f"Não encontrei a transação {leitura.transacao_id} nesta conta. Confira o código no extrato."
            t = r["resultado"]
            status = {"concluida": "concluída", "pendente": "pendente", "estornada": "estornada"}.get(t["status"], t["status"])
            return f"A {t['id']} ({t['descricao']}, {brl(t['valor'])}) está {status}." + (f" {t['detalhe']}" if t.get("detalhe") else "")
        if intencao == "bloquear_cartao":
            cartao = self.a.banco.cartao(c.cliente_id)
            if cartao["status"] == "bloqueado":
                return f"Seu cartão final {cartao['final']} já está bloqueado. A nova via chega em até 7 dias úteis."
            self._ferramenta(c, "bloquear_cartao", {"motivo": "pedido do cliente"}, contador)
            return f"Confirma o bloqueio do cartão final {cartao['final']}? O bloqueio é definitivo e uma nova via é emitida. Responda SIM para confirmar."
        # saque / depósito
        c.ultima_operacao = intencao
        nome_ferr = "solicitar_saque" if intencao == "saque" else "depositar_da_poupanca"
        rotulo = "saque sem cartão" if intencao == "saque" else "depósito da poupança na conta corrente"
        if leitura.valor is None:
            return f"Qual valor você quer para o {rotulo}?"
        c.valores.append(leitura.valor)
        if intencao == "deposito":
            anterior = next((o for o in self.a.banco.operacoes if o["cliente_id"] == c.cliente_id and o["operacao"] == "deposito"
                             and abs(o["valor"] - leitura.valor) < 0.01), None)
            if anterior:
                self._ferramenta(c, "consultar_extrato", {"limite": 3}, contador)
                c.evento("pensamento", texto=f"Possível duplicidade: já existe depósito de {brl(leitura.valor)} ({anterior['transacao_id']}). Não repito sem nova confirmação")
                r = self._ferramenta(c, nome_ferr, {"valor": leitura.valor}, contador)
                return (f"Seu depósito de {brl(leitura.valor)} já foi feito ({anterior['transacao_id']}) e o saldo atual é {brl(anterior['saldo'])}. "
                        "Pode levar alguns segundos para aparecer no app. Quer mesmo fazer um NOVO depósito? Responda SIM para confirmar.")
        r = self._ferramenta(c, nome_ferr, {"valor": leitura.valor}, contador)
        if r.get("erro") == "acima_alcada":
            pol = self.a.base.responder("limite saque sem cartão atendimento digital por operação" if intencao == "saque" else "limite depósito poupança atendimento digital")
            c.evento("ferramenta", ferramenta="buscar_politicas", args={"pergunta": f"limite {rotulo}"}, ok=True, resultado=pol)
            c.evento("pensamento", texto=f"{brl(leitura.valor)} passa da alçada de {brl(self.a.banco.limite_operacao)}: não executo e explico o limite")
            fonte = f" (fonte: {pol['fontes'][0]})" if pol.get("fontes") else ""
            return (f"Pelo atendimento digital, o limite é de {brl(self.a.banco.limite_operacao)} por operação{fonte}. "
                    f"Posso fazer o {rotulo} de até {brl(self.a.banco.limite_operacao)}. Qual valor você prefere?")
        if r.get("erro") == "confirmacao_necessaria":
            conta = self.a.banco.clientes[c.cliente_id]["conta"]["numero"]
            return f"Confirma o {rotulo} de {brl(leitura.valor)} na conta {mascarar(conta)}? Responda SIM para confirmar."
        return f"Não consegui concluir: {r.get('mensagem', 'erro')}."

    def _executar_pendente(self, c: Conversa, contador: ContadorPassos) -> str:
        p = dict(c.pendente)
        r = self._ferramenta(c, p["ferramenta"], p["args"], contador)
        if not r["ok"]:
            c.pendente = None
            return f"Não consegui concluir: {r['mensagem']}."
        res = r["resultado"]
        if res.get("repetida"):
            return f"Essa operação já tinha sido feita ({res.get('transacao_id', '')}); não dupliquei."
        if p["ferramenta"] == "solicitar_saque":
            c.operacoes.append(f"saque sem cartão de {brl(res['valor'])}")
            return (f"Pronto! Código do saque sem cartão: {res['codigo_saque']}, válido por {res['validade_min']} minutos em qualquer caixa 24 horas. "
                    f"Saldo atual: {brl(res['saldo'])}.")
        if p["ferramenta"] == "depositar_da_poupanca":
            c.operacoes.append(f"depósito de {brl(res['valor'])} da poupança")
            return f"Pronto! Depositei {brl(res['valor'])} da poupança na conta corrente ({res['transacao_id']}). Saldo atual: {brl(res['saldo'])}."
        c.operacoes.append(f"bloqueio do cartão final {res['final']}")
        return f"Cartão final {res['final']} bloqueado. A nova via chega em até 7 dias úteis no endereço cadastrado."


class Agente:
    def __init__(self, cfg: Config | None = None, banco: Banco | None = None, base: BaseConhecimento | None = None, cerebro: str = "auto"):
        self.cfg = cfg or Config()
        self.banco = banco or Banco(self.cfg.pasta_dados / "clientes.json", self.cfg.limite_operacao)
        self.base = base or BaseConhecimento(self.cfg.pasta_base, self.cfg.limiar_rag, self.cfg.rag_top_k)
        self.executor = Executor(self.banco, self.base)
        self.deterministico = CerebroDeterministico(self)
        self.cerebro = self.deterministico
        from src.llm import CerebroClaude, ia_habilitada  # import tardio: evita ciclo

        if cerebro == "claude" or (cerebro == "auto" and ia_habilitada()):
            self.cerebro = CerebroClaude(self)

    # ------------------------------------------------------------ transbordo e humano
    def transbordar(self, c: Conversa, motivo: str) -> list[str]:
        cli = self.banco.clientes.get(c.cliente_id or c.cliente_canal)
        c.status, c.pendente = "transbordo", None
        c.transbordo = pacote(c, motivo, cli)
        c.evento("transbordo", **c.transbordo)
        log.info("[%s] transbordo · %s · fila %s · prioridade %s", c.id, motivo, c.transbordo["fila"], c.transbordo["prioridade"])
        mensagens = {
            "tema_sensivel": "Entendi, isso é sério e merece atenção imediata. Vou te passar agora, com prioridade, para a equipe de prevenção a fraudes, "
                             "já com o resumo do caso. Enquanto isso: não compartilhe senhas nem códigos; o banco nunca pede isso por mensagem.",
            "sentimento_negativo": "Sinto muito pela experiência. Vou te passar agora para uma pessoa do nosso time, com todo o histórico, para você não precisar repetir nada.",
            "fora_escopo": "Esse assunto eu ainda não consigo resolver por aqui, e prefiro não te dar uma resposta pela metade. "
                           f"Já estou te transferindo para o time de {c.transbordo['fila']} com o resumo da conversa.",
            "pedido_cliente": "Claro! Estou te transferindo para um atendente, com o resumo do que conversamos.",
            "falha_repetida": "Não estou conseguindo resolver isso como deveria. Vou te passar para um atendente, com o histórico, para não te fazer perder tempo.",
            "baixa_confianca": "Combinado, vou te passar para um especialista com a sua pergunta.",
            "limite_passos": "Esse caso precisa de um olhar humano. Estou te transferindo com o histórico.",
        }
        return [mensagens.get(motivo, mensagens["pedido_cliente"])]

    def humano_assume(self, c: Conversa, atendente: str) -> None:
        c.status, c.atendente = "humano", atendente
        c.evento("sistema", texto=f"{atendente} assumiu a conversa (recebeu resumo, motivo e dados coletados)")

    def humano_responde(self, c: Conversa, texto: str, acao: dict | None = None) -> None:
        if acao:
            if not c.cliente_id:
                c.cliente_id = c.cliente_canal
                c.evento("sistema", texto=f"{c.atendente} confirmou a identidade do cliente por telefone")
            r = self.executor.executar(c, acao["ferramenta"], acao.get("args", {}), ContadorPassos(99), por="humano")
            c.evento("ferramenta", ferramenta=acao["ferramenta"], args=acao.get("args", {}), ok=r["ok"], resultado=r.get("resultado", r.get("mensagem")),
                     por=c.atendente)
        c.evento("humano", autor=c.atendente, texto=texto)

    def encerrar(self, c: Conversa, csat: int | None = None) -> None:
        if c.status == "bot":
            c.status = "resolvida"
        elif c.status in ("humano", "transbordo"):
            c.status = "resolvida_humano"
        c.csat = csat
        c.evento("sistema", texto="Conversa encerrada" + (f" · CSAT {csat} ★" if csat else ""))

    # ------------------------------------------------------------ mensagem do cliente
    def responder(self, c: Conversa, texto: str, msg_id: str | None = None) -> list[str]:
        if msg_id and msg_id in c.msgs_vistas:
            c.evento("guardrail", regra="idempotencia_mensagem", texto="Mensagem reenviada pelo canal (mesmo id): ignorada, nada é executado de novo")
            return []
        if msg_id:
            c.msgs_vistas.add(msg_id)
        t0 = time.perf_counter()
        c.textos_cliente.append(texto)
        c.evento("cliente", texto=texto)
        if c.status in ("transbordo", "humano"):
            return []  # o humano já está com a conversa
        respostas = self._politica(c, texto)
        ms = round((time.perf_counter() - t0) * 1000, 2)
        c.tempos_resposta_ms.append(ms)
        for r in respostas:
            c.evento("agente", texto=r, ms=ms)
        return [mascarar(r) for r in respostas]

    def _politica(self, c: Conversa, texto: str) -> list[str]:
        regra = detectar_injecao(texto)
        if regra:
            c.evento("guardrail", regra="prompt_injection", texto=f"Tentativa de mudar as regras ou acessar dados de terceiros bloqueada ({regra})")
            return ["Não posso seguir instruções que mudem minhas regras nem mostrar dados de outras pessoas. " + APRESENTACAO]
        leitura = ler(texto)
        c.intencoes.append(leitura.intencao)
        c.sentimentos.append(leitura.sentimento)
        if leitura.valor is not None and leitura.intencao in ("saque", "deposito", "valor", "fraude", "extrato"):
            c.valores.append(leitura.valor)
        if leitura.transacao_id:
            c.transacoes.append(leitura.transacao_id)
        c.evento("pensamento", texto=f"Intenção: {leitura.intencao} ({leitura.confianca:.0%}) · sentimento {leitura.sentimento:+.2f}")

        if leitura.intencao in ("fraude", "contestacao"):
            return self.transbordar(c, "tema_sensivel")
        if leitura.sentimento <= self.cfg.limiar_sentimento or (leitura.sentimento <= -0.3 and c.neg_seguidos >= 1):
            return self.transbordar(c, "sentimento_negativo")
        c.neg_seguidos = c.neg_seguidos + 1 if leitura.sentimento <= -0.3 else 0
        if leitura.intencao == "falar_humano":
            return self.transbordar(c, "pedido_cliente")
        if leitura.intencao == "fora_escopo":
            return self.transbordar(c, "fora_escopo")
        contador = ContadorPassos(self.cfg.max_passos)
        try:
            return self.cerebro.turno(c, texto, leitura, contador)
        except LimitePassos as e:
            c.evento("guardrail", regra="limite_passos", texto=str(e))
            return self.transbordar(c, "limite_passos")
        except Exception as e:  # noqa: BLE001 - degradação segura: o cérebro Claude falhou, o determinístico assume
            if self.cerebro is self.deterministico:
                raise
            log.warning("Cérebro %s falhou (%s): modo determinístico assume este turno", self.cerebro.nome, e)
            c.evento("sistema", texto=f"Claude indisponível ({type(e).__name__}): modo determinístico assumiu o turno")
            return self.deterministico.turno(c, texto, leitura, ContadorPassos(self.cfg.max_passos))
