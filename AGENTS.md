# AGENTS.md

Aplicativo local Windows (FastAPI + HTML/CSS/JS) para preparar gravações `.mkv` do OBS para o YouTube.

- Faça alterações mínimas e diretas, mantendo textos da interface em pt-BR simples.
- Não mescle, não crie tags, não enfraqueça testes/lint/tipos e adicione arquivos ao Git pelo nome.
- Validação: `mypy app && ruff check app tests && coverage run -m pytest -q`.
- Declare o que depende de Windows/GPU e não foi testado.
