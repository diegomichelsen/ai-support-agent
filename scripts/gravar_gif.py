"""
Grava docs/demo.gif a partir da stack real rodando (docker compose up).

    pip install playwright && playwright install chromium
    python scripts/gravar_gif.py                   # ou: bash scripts/gravar_gif.sh (sobe a stack e grava)

Roteiro:
    1. Painel (http://localhost:8000): ▶ Executar manda os 8 clientes pelos webhooks do n8n, conversas lado a lado
    2. Caixa de entrada: raciocínio, chamadas de ferramenta e o pacote do transbordo que o humano recebe
    3. n8n · Executions: uma execução por mensagem, com o caminho (resposta ou fila humana)
    4. Avaliação automática e desempenho

Login no n8n: N8N_EMAIL / N8N_SENHA. Se o n8n ainda não tem dono, o script cria um com esses dados
(padrão demo@atendimento.exemplo / Atendimento#2026, só para a sua máquina). Requer ffmpeg no PATH.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx
from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(__file__).resolve().parent.parent
API = os.getenv("API_URL", "http://localhost:8000")
N8N = os.getenv("N8N_URL", "http://localhost:5678")
EMAIL = os.getenv("N8N_EMAIL", "demo@atendimento.exemplo")
SENHA = os.getenv("N8N_SENHA", "Atendimento#2026")
CHROME = os.getenv("CHROME_PATH")  # opcional: outro Chromium
LARGURA, ALTURA, SAIDA_LARGURA = 1280, 1166, 960
FONTE = next((f for f in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/Library/Fonts/Arial Bold.ttf",
                          "C:/Windows/Fonts/arialbd.ttf") if Path(f).exists()), None)


def preparar_n8n() -> None:
    if httpx.get(f"{N8N}/rest/settings", timeout=10).json()["data"]["userManagement"].get("showSetupOnFirstLoad"):
        httpx.post(f"{N8N}/rest/owner/setup", json={"email": EMAIL, "firstName": "Demo", "lastName": "Atendimento", "password": SENHA},
                   timeout=10).raise_for_status()
        print(f"n8n: dono criado ({EMAIL})")


async def fechar_avisos(page) -> None:
    """Fecha o painel "Production Checklist" e outros avisos do n8n, se aparecerem."""
    for _ in range(2):
        await page.keyboard.press("Escape")
    ignorar = page.get_by_text("Ignore for all workflows")
    if await ignorar.count() and await ignorar.first.is_visible():
        await ignorar.first.click()
        await page.wait_for_timeout(400)


class Gravador:
    def __init__(self, pasta: Path):
        self.pasta, self.n, self.legenda = pasta, 0, ""
        self.duracoes: list[float] = []
        self.fonte = ImageFont.truetype(FONTE, 22) if FONTE else ImageFont.load_default()

    async def quadro(self, page, segundos: float = 0.35) -> None:
        caminho = self.pasta / f"{self.n:04d}.png"
        await page.screenshot(path=str(caminho))
        img = Image.open(caminho).convert("RGB")
        if self.legenda:
            d = ImageDraw.Draw(img, "RGBA")
            w = d.textlength(self.legenda, font=self.fonte) + 40
            d.rounded_rectangle([(LARGURA - w) / 2, ALTURA - 70, (LARGURA + w) / 2, ALTURA - 26], 12, fill=(17, 20, 38, 230))
            d.text((LARGURA / 2, ALTURA - 48), self.legenda, font=self.fonte, fill="white", anchor="mm")
        img.resize((SAIDA_LARGURA, round(ALTURA * SAIDA_LARGURA / LARGURA)), Image.LANCZOS).save(caminho)
        self.duracoes.append(segundos)
        self.n += 1

    async def durante(self, page, segundos: float, intervalo: float = 0.45, ate=None) -> None:
        fim = time.time() + segundos
        while time.time() < fim:
            t0 = time.time()
            await self.quadro(page, intervalo)
            if ate and await ate():
                break
            await asyncio.sleep(max(0, intervalo - (time.time() - t0)))

    def montar(self, destino: Path) -> None:
        lista = self.pasta / "quadros.txt"
        linhas = [f"file '{self.pasta / f'{i:04d}.png'}'\nduration {d:.2f}" for i, d in enumerate(self.duracoes)]
        lista.write_text("\n".join(linhas) + f"\nfile '{self.pasta / f'{self.n - 1:04d}.png'}'\n")
        paleta = self.pasta / "paleta.png"
        base = ["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lista)]
        subprocess.run(base + ["-vf", "palettegen=max_colors=96:stats_mode=diff", str(paleta)], check=True)
        subprocess.run(base + ["-i", str(paleta), "-lavfi", "paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
                               "-loop", "0", str(destino)], check=True)


async def gravar(destino: Path) -> None:
    from playwright.async_api import async_playwright

    httpx.get(f"{API}/health", timeout=5).raise_for_status()
    preparar_n8n()
    pasta = Path(tempfile.mkdtemp(prefix="gif_"))
    g = Gravador(pasta)
    async with async_playwright() as p:
        nav = await p.chromium.launch(executable_path=CHROME) if CHROME else await p.chromium.launch()
        ctx = await nav.new_context(viewport={"width": LARGURA, "height": ALTURA}, timezone_id="America/Sao_Paulo",
                                    locale="pt-BR", color_scheme="light")
        (await ctx.request.post(f"{N8N}/rest/login", data={"emailOrLdapLoginId": EMAIL, "password": SENHA})).ok or sys.exit("Login no n8n falhou: defina N8N_EMAIL e N8N_SENHA")
        painel = await ctx.new_page()

        # 1. Painel → webhooks reais do n8n, 8 clientes em paralelo
        await painel.goto(f"{API}/painel/")
        await painel.wait_for_selector("#modo.vivo")
        await painel.wait_for_timeout(800)
        g.legenda = "1 · ▶ Executar: 8 clientes em paralelo, cada mensagem passa pelo webhook do n8n"
        await g.durante(painel, 1.6)
        await painel.click("#executar")
        await g.durante(painel, 120, intervalo=0.8, ate=lambda: painel.is_enabled("#executar"))
        g.legenda = "5 resolvidas pelo agente: saldo, extrato, saque com limite, depósito sem duplicar, RAG"
        await g.durante(painel, 2.8)
        g.legenda = "3 transbordos: irritação, fraude (prioridade alta) e fora de escopo; o humano assume"
        await g.durante(painel, 2.8)

        # 2. Detalhe: raciocínio, ferramentas e pacote do transbordo
        await painel.click('.card[data-id="S7"]')
        await painel.wait_for_timeout(500)
        g.legenda = "2 · O humano recebe resumo, motivo e dados coletados, e age pelo back-office"
        await g.durante(painel, 3.2)
        await painel.click('.rc[data-id="S3"]')
        await painel.wait_for_timeout(400)
        detalhe = painel.locator("details.tc").nth(2)
        if await detalhe.count():
            await detalhe.click()
        g.legenda = "Escrita só com SIM do cliente, alçada de R$ 1.000 e chave de idempotência"
        await g.durante(painel, 3.2)

        # 3. n8n · execuções criadas pelos webhooks
        n8n = await ctx.new_page()
        await n8n.goto(f"{N8N}/workflow/supAtendimento1/executions")
        await n8n.wait_for_timeout(3500)
        await fechar_avisos(n8n)
        g.legenda = "3 · n8n: uma execução por mensagem, com o caminho (resposta ou fila humana)"
        await g.durante(n8n, 2.6)
        itens = n8n.get_by_text("Succeeded in")
        alvo = None
        for i in range(min(await itens.count(), 40)):
            await itens.nth(i).click()
            await n8n.wait_for_timeout(700)
            if await n8n.get_by_text("2. Fila humana + alerta (prioridade)").count():
                alvo = i
                break
        if alvo is not None:
            await fechar_avisos(n8n)
            g.legenda = "3 · n8n: mensagem com transbordo → fila humana + alerta → resposta no canal"
            await g.durante(n8n, 3.0)

        # 4. Avaliação automática e desempenho
        await painel.bring_to_front()
        await painel.click('button[data-v="aval"]')
        await painel.wait_for_timeout(500)
        g.legenda = "4 · Avaliação no CI: resolução, acerto de transbordo, alucinação e guardrails"
        await g.durante(painel, 3.2)
        await painel.click('button[data-v="desemp"]')
        await painel.wait_for_timeout(500)
        g.legenda = "Métricas: resolução automática, tempo de resposta, motivos de transbordo e CSAT"
        await g.durante(painel, 3.2)
        await painel.click('button[data-v="vivo"]')
        await painel.wait_for_timeout(400)
        g.legenda = ""
        await g.durante(painel, 1.5)
        await nav.close()
    g.montar(destino)
    shutil.rmtree(pasta, ignore_errors=True)
    print(f"GIF gravado: {destino} ({destino.stat().st_size / 1e6:.1f} MB, {g.n} quadros)")


if __name__ == "__main__":
    asyncio.run(gravar(Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "docs" / "demo.gif"))
