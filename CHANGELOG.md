# Changelog

Mudanças relevantes deste projeto. O formato segue o [Keep a Changelog](https://keepachangelog.com/pt-BR/1.1.0/), e as versões seguirão o [Versionamento Semântico](https://semver.org/lang/pt-BR/). As atualizações diárias do painel não são listadas.

## Não lançado

### Adicionado

- Agente de atendimento com ferramentas bancárias, confirmação do cliente, limite de valor e idempotência (2026-12-07).
- RAG com citação de fonte e recusa, guardrails em código e transbordo para humano (2026-12-07).
- Avaliação automática com 30 casos no CI, três workflows do n8n e painel no GitHub Pages (2026-12-07).
- Documentação em `docs/`: arquitetura, regras e guardrails, operação e contexto (2027-01-02).
- Guia de contribuição e este changelog (2027-01-02).

### Alterado

- README reorganizado, com os detalhes em `docs/` (2027-01-02).
- Dependências com versões exatas; ferramentas de desenvolvimento separadas em `requirements-dev.txt` e fora da imagem Docker (2027-01-02).
