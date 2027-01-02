# Como contribuir

Sugestões e correções são bem-vindas. Para mudanças grandes, abra antes uma [issue](https://github.com/diegomichelsen/ai-support-agent/issues) explicando o problema.

## Preparar o ambiente

Requer Python 3.10 ou mais recente.

```bash
git clone https://github.com/diegomichelsen/ai-support-agent.git
cd ai-support-agent
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
```

Nenhuma chave é necessária: sem `ANTHROPIC_API_KEY`, o agente roda no modo determinístico.

## Antes de abrir o pull request

Rode as mesmas verificações do CI:

```bash
ruff check src tests scripts
pytest
python -m src.avaliacao --gate
python -m src.gerar_dados && python scripts/gerar_workflows.py
git diff --exit-code data n8n/workflows
```

- Crie uma branch a partir da `main`, por exemplo `feat/canal-whatsapp` ou `fix/limite-saque`.
- Use [Conventional Commits](https://www.conventionalcommits.org/pt-br/): `feat:`, `fix:`, `docs:`, `test:`, `chore:`.
- Mudou comportamento? Inclua um teste e, se for regra do agente, um caso de avaliação em `src/gerar_dados.py`.
- Registre a mudança em [CHANGELOG.md](CHANGELOG.md), na seção **Não lançado**.

## Arquivos gerados

Não edite à mão; altere o gerador e rode de novo:

| Arquivo | Gerado por |
|---|---|
| `data/` | `python -m src.gerar_dados` |
| `n8n/workflows/` | `python scripts/gerar_workflows.py` |
| `docs/resultado.json` e os dados de `docs/index.html` | `python -m src.atendimento` |
| `requirements*.txt` | `uv pip compile` (abaixo) |

## Atualizar dependências

As dependências diretas ficam nos arquivos `.in`; os `.txt` guardam as versões exatas. Com o [uv](https://docs.astral.sh/uv/) instalado:

```bash
uv pip compile --universal --python-version 3.10 --upgrade requirements.in -o requirements.txt
uv pip compile --universal --python-version 3.10 --upgrade requirements-dev.in -o requirements-dev.txt
```

## Publicar uma versão

1. Em um pull request, atualize `VERSAO` em `src/config.py` e mova os itens de **Não lançado** para `## [X.Y.Z] - AAAA-MM-DD` no CHANGELOG.
2. Depois do merge, crie a tag: `git tag vX.Y.Z && git push origin vX.Y.Z`. O GitHub Actions confere a versão e cria a release com essas notas.

## Segurança e dados

Nunca envie chaves, o arquivo `.env` ou dados reais de clientes. Todos os dados do projeto são fictícios.
