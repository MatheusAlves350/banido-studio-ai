# AGENTS.md

Guia para agentes de código que trabalham no **Banido Studio AI**. Leia antes de alterar qualquer arquivo.

## 1. O produto

Aplicativo **local** (Windows, abre no navegador) que transforma gravações `.mkv` do OBS em legenda, identificação de quem falou, títulos, capítulos, melhores momentos, cortes sem perda e pacote de publicação para o YouTube.

- **Usuários:** pessoas sem formação técnica, algumas com PCs modestos.
- **Hardware de referência:** GPU NVIDIA com 8 GB de VRAM.
- **Prioridade:** qualidade acima de velocidade.
- **Publicação no YouTube é manual** (copiar e colar).
- **Licença:** GNU GPL-3.0 (repositório público).

## 2. Regras obrigatórias

1. **Simplicidade em primeiro lugar:** código mínimo para problemas reais, sem recursos extras, abstrações ou configurabilidade não solicitados.
2. **Sem coautoria ou atribuição de IA** em commits, PRs, branches, issues e comentários: nada de `Co-Authored-By`, "Generated with …", "Requested by" ou link de sessão.
3. **Branches** com nome descritivo (`tipo/descricao-curta`, ex.: `fix/capitulo-duracao-zero`). Nunca usar o prefixo `claude/`.
4. **Não mesclar, não criar tag, não publicar release** sem pedido explícito do mantenedor.
5. **Nunca pular, desativar ou enfraquecer** teste, lint, tipos ou cobertura para o CI ficar verde.
6. **Sem dados pessoais ou segredos** no repositório (ele é público): chaves, `.env`, amostras de voz, transcrições reais, caminhos com nome de usuário.
7. **Não usar `git add -A`.** `Desinstalar_Banido_Studio.bat` pode aparecer como modificado por causa do fim de linha (CRLF). Adicione os arquivos pelo nome.

## 3. Comandos

O programa é suportado somente no Windows. O CI (`.github/workflows/ci.yml`) roda `lint-and-test` em `ubuntu-latest` e `windows-test` em `windows-latest` (com Python 3.11 e Node 20, sem torch, Whisper ou SpeechBrain) e consolida ambos no job agregador `ci-gate`.

- **Proteção da branch `main` (`ci-gate`):** o job `ci-gate` (`needs: [lint-and-test, windows-test]`, `if: always()`) exige resultado `success` em todos os jobs obrigatórios e atua como status check único no ruleset `Proteger main` (`id: 28038928`). Ao adicionar qualquer novo job crítico em `.github/workflows/ci.yml`, conecte-o à lista `needs` e à verificação de resultados do `ci-gate` no mesmo PR para que ele passe a bloquear merges automaticamente.

```bash
pip install --require-hashes -r requirements-dev.lock
export BANIDO_BASE_DIR=/tmp/banido_data BANIDO_OBS_DIR=/tmp/banido_obs BANIDO_TEMP_DIR=/tmp/banido_tmp

mypy app
python -c "import ast, pathlib; [ast.parse(f.read_text(encoding='utf-8'), filename=str(f)) for f in pathlib.Path('app').rglob('*.py')]"
find app/static -name '*.js' -print0 | xargs -0 -n1 node --check
biome lint app/static                          # binário único (versão fixada em biome.json / ci.yml)
ruff check app tests
ruff format --check app tests                  # formatar localmente: ruff format app tests
coverage run -m pytest -q -m "not benchmark" && coverage report   # piso: 55%
```

- **Atualizar dependências de desenvolvimento (`requirements-dev.lock`):** edite `requirements-dev.txt` e regenere o lockfile universal (Linux + Windows, Python 3.11) com hashes SHA-256 antes de abrir PR:
  `uv pip compile --universal --python-version 3.11 --generate-hashes requirements-dev.txt -o requirements-dev.lock`

- **Rodar microbenchmarks sob demanda:** `pytest -m benchmark` (executa localmente os benchmarks de tempo de parede excluídos do CI padrão).
No Windows (equivalente ao `windows-test`), além de `pytest -q --tb=short`, valide a sintaxe dos scripts PowerShell em `installer/` (`Instalar.ps1`, `InstalarSemPerguntas.ps1` e `Desinstalar.ps1`) via `[System.Management.Automation.Language.Parser]::ParseFile(...)`.

- **Auditar e atualizar o ruleset `Proteger main` (`id: 28038928`):** aplicar a troca de `required_status_checks` em duas etapas seguras — primeiro mesclar a criação de `ci-gate` em `main` e aguardar uma execução verde; depois executar o `PUT` abaixo preservando `enforcement: active`, `deletion` e `non_fast_forward`:

```bash
# Auditar o ruleset atual (antes e depois da atualização)
gh api repos/MatheusAlves350/banido-studio-ai/rulesets/28038928 \
  --jq '{id, name, target, enforcement, conditions, bypass_actors, rules}'

# Atualizar required_status_checks para exigir ci-gate preservando deletion e non_fast_forward
gh api repos/MatheusAlves350/banido-studio-ai/rulesets/28038928 \
  --jq '{
    name,
    target,
    enforcement,
    conditions,
    bypass_actors: (.bypass_actors // []),
    rules: (
      .rules | map(
        if .type == "required_status_checks" then
          .parameters.required_status_checks = [{"context": "ci-gate"}]
        else
          .
        end
      )
    )
  }' | gh api --method PUT repos/MatheusAlves350/banido-studio-ai/rulesets/28038928 --input -
```

- **Instalador Windows (PowerShell + Inno Setup):** no Windows (PowerShell 7 / `pwsh`), valide sintaxe, análise estática e compilação antes de abrir PR:

```powershell
# 1. Verificação sintática dos scripts PowerShell
Get-ChildItem installer -Filter '*.ps1' | ForEach-Object {
  $t = $null; $e = $null
  [void][System.Management.Automation.Language.Parser]::ParseFile($_.FullName, [ref]$t, [ref]$e)
  if ($e) { throw "$($_.Name): $($e | Out-String)" }
}

# 2. Análise estática com PSScriptAnalyzer
Install-Module -Name PSScriptAnalyzer -Scope CurrentUser -Force -Repository PSGallery
Get-ChildItem installer -Filter '*.ps1' | ForEach-Object {
  Invoke-ScriptAnalyzer -Path $_.FullName -Settings installer/PSScriptAnalyzerSettings.psd1
}

# 3. Compilar installer/banido_studio.iss (requer Inno Setup 6.7.1; adicione -InstallInnoSetup para instalar via Chocolatey)
./installer/build_installer.ps1 -Version 0.0.0-dev
```

- **Biome local (sem `node_modules`):** baixe o binário da versão fixada em `biome.json` (ex.: `curl -sSL -o /tmp/biome https://github.com/biomejs/biome/releases/download/%40biomejs%2Fbiome%402.6.12/biome-linux-x64 && chmod +x /tmp/biome`) e execute `/tmp/biome lint app/static` (ou `biome lint app/static` se estiver no `PATH`).

- **Pre-commit local:** `.pre-commit-config.yaml` executa os hooks locais `ruff-check`, `ruff-format-check`, `mypy` (`mypy app`), `js-syntax-check` (`node --check` em cada `.js` alterado de `app/static/`) e `biome-lint` (`biome lint`) usando as ferramentas do ambiente ativo (`pre-commit install` / `pre-commit run --all-files`).

- **Rodar o painel:** `python -m app.main` (ou `Iniciar_Banido_Studio.bat`), em `http://127.0.0.1:8765`.
- **Instalação completa:** `requirements.txt`, com PyTorch CUDA instalado antes. Ver `README.md`.
- **Release:** `.github/workflows/release.yml` compila o instalador (Inno Setup 6.7.1) em Windows via `installer/build_installer.ps1` quando uma tag `v*` é enviada.

## 4. Arquitetura

| Parte | Onde | Papel |
|---|---|---|
| Painel e API | `app/main.py`, `app/routers/` | FastAPI; precisa continuar respondendo durante o processamento |
| Processamento pesado | `app/worker.py`, `app/worker_control.py` | Subprocesso com GPU e FFmpeg |
| Transcrição | `app/transcription/` | faster-whisper `large-v3`, blocos de 5 min, checkpoints em JSON |
| Vozes | `app/voice_bank*.py` | SpeechBrain ECAPA-TDNN, em subprocesso isolado |
| IA | `app/ai/` | Gemini, NVIDIA NIM, Ollama (opcional, local); Claude Web por copiar e colar |
| Visão | `app/mosaic_generator.py`, `app/extra_mosaics.py`, `app/thumbnails.py` | Mosaico 4x4 e miniaturas |
| Subprocessos | `app/win_subproc.py` | Usar `run_silent`/`popen_silent`, para não abrir janelas de console |
| Cortes e capítulos | `app/lossless_media.py`, `app/clip_*.py`, `app/cut_batch.py` | `ffmpeg -c:v copy`, `mkvpropedit` |
| Interface | `app/static/` | HTML, CSS e JavaScript puros |
| Configuração | `app/config.py`, `app/env_settings.py` | `.env` e editor visual |

Detalhes em `docs/ARCHITECTURE.md`.

**Faixas de áudio do OBS:** 6 faixas (Mix, Host, Discord, Jogo, Desktop, Soundpad), 2 faixas ou 1 faixa. Os três casos precisam continuar funcionando.

## 5. Convenções que o código exige

1. **Fronteiras de importação** (`tests/test_fronteiras_importacao.py`):
   - o painel não importa bibliotecas de GPU/IA no topo dos arquivos;
   - só `app.main` importa `app.routers`;
   - `app.ai` e `app.transcription` não dependem de FastAPI.
2. **GPU:** um vídeo por vez (`PROCESS_LOCK`). Liberar a VRAM do Whisper antes de carregar outro modelo.
3. **Vozes em subprocesso** (`BANIDO_ISOLATE_VOICE_SUBPROCESS`): não voltar ao modo no mesmo processo como padrão, por causa da queda `0xC0000409`.
4. **Segurança:**
   - rotas `/api/` exigem `X-Banido-Token`;
   - acesso em rede exige senha; `TrustedHostMiddleware` valida o `Host`;
   - caminhos vindos do usuário ficam contidos nas pastas permitidas;
   - chaves sempre mascaradas; o relatório de problema é sanitizado;
   - atualizador confere tamanho e SHA-256 do instalador. **Não renomear** `BanidoStudio-Setup.exe` nem `BanidoStudio-Setup.exe.sha256`.
5. **Substituição segura de vídeo original:** nunca sobrescrever ou substituir o arquivo original sem validar **duração e tamanho** do temporário; descartar o temporário inválido e cobrir com teste de temporário truncado (lição do PR `#172`).
6. **XSS:** todo valor em `innerHTML` passa por `escapeHtml`/`esc` (`tests/test_innerhtml_seguro.py`).
7. **Nova variável `BANIDO_*`:** incluir no editor de `.env` ou em `FORA_DO_EDITOR`, com o motivo (`tests/test_env_settings.py`).
8. **Zero chamadores estáticos não prova código morto:** há reexportações e acesso dinâmico. Buscar também pelo nome em texto, inclusive nos testes.
9. **Windows é o alvo real:** atenção a `cp1252`/UTF-8, caminhos UNC e longos, `subprocess` sem janela. O que depende de Windows ou GPU e não foi testado deve ser declarado como **não verificado**.

## 6. Interface e texto

- Tudo que o usuário vê é **pt-BR simples**, sem jargão.
- **100% offline:** sem CDN, sem Google Fonts.
- Manter o **fluxo guiado em 4 etapas:** escolher, processar, conferir vozes, publicar.
- Tema escuro (padrão), claro e alto contraste. Acessibilidade **WCAG 2.1 AA**.
- Sem `alert()`/`confirm()`: usar os diálogos e toasts do projeto.
- **Sem clichês visuais:** gradiente roxo/azul, neon, glassmorphism, faixa colorida em card, ícone colorido em todo indicador, emoji em título.
- Ninguém precisa digitar caminho ou editar `.env` à mão.
- Erros explicam **o que aconteceu** e **o que fazer agora** (`app/friendly_errors.py`).

## 7. Decisões já tomadas (não reabrir sem pedido)

| Assunto | Decisão |
|---|---|
| Publicação via API do YouTube, Shorts/vertical, monetização | Fora de escopo |
| Assinatura digital do instalador | Sem interesse por ora |
| Migração para Rust | Descartada (`docs/referencia-rust/` é só referência) |
| Comparação de modelos de transcrição (D6 / PR `#43` / issue `#62`) | Descartada |
| Dividir arquivos apenas por tamanho | Não fazer (issue `#14` encerrada) |
| Normalização de áudio | Manter passada única e preservar o mix original (Faixa 1) como faixa extra de backup lossless, com opção de desativar e botão para remover depois |
| Modo `ai_only` e subpastas do OBS | Manter o comportamento atual |
| Limite de tokens em vídeo longo (`#128`) | O aviso atual basta |
| Versões de `ctranslate2`/`torch` (`#127`) | Não fixar ainda; observar o subprocesso isolado |
| `app/obs_fixer.py` | Não alterar sem pedido |

## 8. Armadilhas conhecidas

- O YouTube **ignora capítulos embutidos no MKV**; usa os da descrição, começando em `00:00:00`.
- `mkvpropedit` pode não estar no `PATH`; o programa procura nos caminhos padrão do Windows.
- A identificação de voz pode criar grupos falsos com risadas e gritos.
- A faixa do Discord costuma chegar baixa (cerca de -44 dB RMS).
- O Gemini é pago por chamada: nunca repetir a chamada automaticamente depois que o streaming começou.
- `tests/test_crash_capture.py` já falhou de forma intermitente no CI. Reexecutar e investigar; não silenciar.

## 9. Antes de encerrar uma tarefa

1. Rodar os comandos da seção 3 e informar o resultado real.
2. Atualizar `README.md`, `CHANGELOG.md` ou `docs/` se o comportamento mudou.
3. Dizer o que **não** foi testado (GPU, Windows, OBS, chamada real de IA).
