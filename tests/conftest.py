"""Configuração global da suíte pytest."""

import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Durante a coleta dos testes, alguns módulos importam `app.main` no nível do módulo
# antes de o pytest definir PYTEST_CURRENT_TEST por teste. Marcar a coleta garante
# que `testserver` seja incluído em ALLOWED_HOSTS para TestClient(app) sem afetar
# execuções fora do pytest nem testes que removem PYTEST_CURRENT_TEST via monkeypatch.
os.environ.setdefault("PYTEST_CURRENT_TEST", "pytest-collection")

# Isola diretórios de dados quando o usuário roda `pytest` diretamente sem exportar BANIDO_*.
if not all(os.environ.get(k) for k in ("BANIDO_BASE_DIR", "BANIDO_OBS_DIR", "BANIDO_TEMP_DIR")):
    _pytest_root = Path(tempfile.mkdtemp(prefix="banido_pytest_"))
    atexit.register(shutil.rmtree, _pytest_root, ignore_errors=True)
    for _env_key, _sub in (
        ("BANIDO_BASE_DIR", "data"),
        ("BANIDO_OBS_DIR", "obs"),
        ("BANIDO_TEMP_DIR", "tmp"),
    ):
        if not os.environ.get(_env_key):
            _target = _pytest_root / _sub
            _target.mkdir(parents=True, exist_ok=True)
            os.environ[_env_key] = str(_target)
