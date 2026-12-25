"""Configuração global da suíte pytest."""

import os

# Durante a coleta dos testes, alguns módulos importam `app.main` no nível do módulo
# antes de o pytest definir PYTEST_CURRENT_TEST por teste. Marcar a coleta garante
# que `testserver` seja incluído em ALLOWED_HOSTS para TestClient(app) sem afetar
# execuções fora do pytest nem testes que removem PYTEST_CURRENT_TEST via monkeypatch.
os.environ.setdefault("PYTEST_CURRENT_TEST", "pytest-collection")
