"""
RAG sobre a base de políticas/FAQ (data/base_conhecimento/*.md), com citação de fonte.

- Cada seção "## " de cada arquivo vira um trecho indexado (BM25, sem dependências externas).
- `buscar()` devolve os trechos mais relevantes com a fonte ("pix_ted.md › TED").
- `responder()` monta uma resposta extrativa: só frases que estão no trecho citado. Se o melhor
  trecho não passa do limiar, a resposta é uma recusa ("não encontrei isso nas nossas políticas"):
  o agente não inventa.
- `fundamentada()` mede alucinação: cada frase da resposta precisa estar apoiada nos trechos citados.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

STOP = set("""a o as os um uma uns umas de do da dos das em no na nos nas por para pra com sem e ou que se ao aos
eu voce voces meu minha meus minhas seu sua tem ter ser esta estou sao foi como qual quais quando onde quanto quanta
isso essa esse este esta nao sim mais menos ja ate tambem me te lhe nos vos ele ela eles elas pelo pela pelos pelas
banco gostaria queria quero saber posso pode podem vou vai faz fazer favor oi ola""".split())

SINONIMOS = {"noite": "noturno", "noturna": "noturno", "custa": "tarifa", "custo": "tarifa", "cobram": "tarifa", "preco": "tarifa",
             "horas": "horario", "hora": "horario", "cai": "compensada", "cair": "compensada", "hoje": "dia", "chega": "chega",
             "via": "via", "codigo": "codigo", "pede": "pede", "pedem": "pede"}


def normalizar(texto: str) -> str:
    texto = unicodedata.normalize("NFKD", texto.lower())
    return "".join(ch for ch in texto if not unicodedata.combining(ch))


def tokens(texto: str) -> list[str]:
    saida = []
    for t in re.findall(r"[a-z0-9]+", normalizar(texto)):
        if t in STOP or len(t) < 2:
            continue
        if re.fullmatch(r"\d+h\d*", t):
            saida.append("horari")  # "17h", "6h30" contam como horário
            continue
        if len(t) > 3 and t.endswith("s") and not t.isdigit():
            t = t[:-1]
        t = SINONIMOS.get(t, t)
        saida.append(t[:6])  # radical simples: "noturno"/"noturna" → "notur"
    return saida


@dataclass
class Trecho:
    fonte: str
    titulo: str
    texto: str
    toks: list[str]

    @property
    def citacao(self) -> str:
        return f"{self.fonte} › {self.titulo}"


class BaseConhecimento:
    def __init__(self, pasta: Path, limiar: float = 3.0, top_k: int = 3):
        self.limiar, self.top_k = limiar, top_k
        self.trechos: list[Trecho] = []
        for arq in sorted(Path(pasta).glob("*.md")):
            for bloco in re.split(r"^## ", arq.read_text(encoding="utf-8"), flags=re.M)[1:]:
                titulo, _, corpo = bloco.partition("\n")
                corpo = corpo.strip()
                self.trechos.append(Trecho(arq.name, titulo.strip(), corpo, tokens(titulo + " " + corpo)))
        n = len(self.trechos)
        self.media = sum(len(t.toks) for t in self.trechos) / max(n, 1)
        df: dict[str, int] = {}
        for t in self.trechos:
            for tok in set(t.toks):
                df[tok] = df.get(tok, 0) + 1
        self.idf = {tok: math.log(1 + (n - f + 0.5) / (f + 0.5)) for tok, f in df.items()}

    def _bm25(self, consulta: list[str], t: Trecho, k1: float = 1.4, b: float = 0.75) -> float:
        s = 0.0
        for tok in set(consulta):
            f = t.toks.count(tok)
            if f:
                s += self.idf.get(tok, 0) * f * (k1 + 1) / (f + k1 * (1 - b + b * len(t.toks) / self.media))
        return s

    def buscar(self, pergunta: str) -> list[dict]:
        consulta = tokens(pergunta)
        notas = sorted(((self._bm25(consulta, t), t) for t in self.trechos), key=lambda x: -x[0])
        return [{"fonte": t.fonte, "titulo": t.titulo, "citacao": t.citacao, "texto": t.texto, "score": round(s, 2)}
                for s, t in notas[: self.top_k] if s > 0]

    def responder(self, pergunta: str) -> dict:
        achados = self.buscar(pergunta)
        consulta = set(tokens(pergunta))
        cobertura = len(consulta & set(tokens(achados[0]["citacao"] + " " + achados[0]["texto"]))) / max(len(consulta), 1) if achados else 0
        if not achados or achados[0]["score"] < self.limiar or cobertura < 0.5:
            return {"encontrou": False, "resposta": "", "fontes": [], "score": achados[0]["score"] if achados else 0.0, "trechos": achados}
        melhor = achados[0]
        frases = [f.strip() for f in re.split(r"(?<=[.!?])\s+", melhor["texto"]) if f.strip()]
        pontuadas = sorted(frases, key=lambda f: -len(consulta & set(tokens(f))))
        escolhidas = [f for f in frases if f in pontuadas[:2] and consulta & set(tokens(f))] or frases[:1]
        return {"encontrou": True, "resposta": " ".join(escolhidas), "fontes": [melhor["citacao"]], "score": melhor["score"],
                "trechos": achados}

    def fundamentada(self, resposta: str, fontes: list[str], minimo: float = 0.7) -> bool:
        """True se cada frase da resposta tem ≥ `minimo` dos seus termos nos trechos citados."""
        base = set()
        for t in self.trechos:
            if t.citacao in fontes:
                base |= set(t.toks)
        if not base:
            return False
        for frase in re.split(r"(?<=[.!?])\s+", resposta):
            toks = set(tokens(frase))
            if toks and len(toks & base) / len(toks) < minimo:
                return False
        return True
