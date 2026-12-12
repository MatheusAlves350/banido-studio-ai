---
titulo: Proposta de guia de contribuição do Banido Studio AI
versao: 1.4
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (release v1.1); padrões de erro das rodadas v1.0 a v1.3 do diagnóstico
situacao: proposta; para virar o CONTRIBUTING.md do repositório, se o Matheus aprovar
---

# Proposta de guia de contribuição — v1.4

## 0. Sobre esta proposta

O repositório ainda não tem `CONTRIBUTING.md` nem modelo de PR. Este texto foi escrito para **virar esse arquivo** sem edição (a partir da seção 1), se o Matheus quiser. As regras vêm de duas fontes:

1. **O que o projeto já pratica:** CI com `ruff`, `mypy`, `node --check` e `pytest` com piso de cobertura; commits no formato `tipo(área): descrição` em português; PRs pequenos com "O que é", "O que muda", "Verificação" e "Como testar no Windows".
2. **Os padrões de erro que as quatro rodadas de diagnóstico encontraram:** 21 achados (F9 a F29) que se repetem em **sete famílias**. Cada regra da seção 4 aponta o achado que a motivou, para que ninguém a leia como burocracia.

**Analogia:** um manual de cozinha escrito a partir das panelas que já queimaram. Cada regra tem uma história.

A lista de checagem para quem revisa está no documento 16.

---

## 1. Para quem é este guia

O Banido Studio AI roda no **Windows** de **cerca de três amigos leigos**, com PCs mais fracos que o do mantenedor. Três princípios valem para toda mudança:

1. **Nada de configuração manual.** Se a mudança exige que alguém edite o `.env`, abra um terminal ou instale algo à mão, ela precisa de tela ou de padrão automático.
2. **Não perder trabalho.** Gravações de horas, cortes e o banco de vozes são difíceis de refazer. Na dúvida, recuse a ação com uma mensagem clara em vez de seguir.
3. **Mensagem que diz o que fazer.** Todo erro que chega à tela diz o que aconteceu e o que a pessoa pode fazer, em português simples.

Decisões registradas que nenhum PR deve contrariar: **sem envio ao YouTube pela API** (publicação só à mão), **sem Shorts**, **sem recursos de monetização**, **assinatura do instalador adiada**.

## 2. Preparar o ambiente

1. Python **3.11** (o mesmo da CI).
2. Dependências leves de teste e lint, sem GPU:

   ```
   python -m venv .venv
   .venv\Scripts\activate        (no Linux: source .venv/bin/activate)
   python -m pip install --upgrade pip
   pip install -r requirements-dev.txt
   ```

3. Para rodar o programa de verdade (transcrição, vozes), use `requirements.txt` e uma placa NVIDIA. Para quase todo PR, as dependências leves bastam.
4. Rode os testes com uma pasta de dados temporária, como a CI faz, para não mexer nos seus dados:

   ```
   set BANIDO_BASE_DIR=%TEMP%\banido_teste_data
   set BANIDO_OBS_DIR=%TEMP%\banido_teste_obs
   set BANIDO_TEMP_DIR=%TEMP%\banido_teste_tmp
   ```

## 3. Antes de abrir um PR

Rode exatamente o que a CI roda:

```
mypy app
ruff check app tests
coverage run -m pytest -q
coverage report
```

E também, se mexeu em JavaScript: `node --check` em cada arquivo alterado de `app/static`.

1. **Cobertura:** a CI falha abaixo de **55%**. Código novo vem com teste.
2. **mypy:** um arquivo que hoje está limpo não pode ganhar erro novo. Se você mexer num arquivo da lista "pendentes" do `mypy.ini` e conseguir limpá-lo, tire-o da lista no mesmo PR.
3. **Tamanho:** um PR resolve **uma coisa**. Se o título precisa de "e", provavelmente são dois PRs.

## 4. Regras que vieram de erros reais

### 4.1 Trabalho longo precisa contar como "ocupado"

**Por quê:** F10, F11 e F25. O lote de cortes e a atualização rodam dentro do servidor e não apareciam nas travas; reiniciar, atualizar ou desligar o PC passava por cima deles.

1. Toda operação que leva mais de alguns segundos e mexe em arquivo de vídeo, no banco ou na instalação **se registra** na verificação de "ocupado" (hoje `ACTIVE_PROCESSES`; depois do E-01, a função única de `app/busy.py`).
2. Toda ação que **encerra, reinicia, substitui ou apaga** algo consulta essa verificação antes e responde **409** com o que está rodando e o que fazer.
3. Operação longa envolvida por `keep_awake.stay_awake()`, para o Windows não suspender no meio.
4. Laço que processa vários vídeos chama `game_guard.wait_while_paused` entre um item e outro, como a transcrição já faz (F22).

### 4.2 Arquivos: nome reservado, gravação em parcial, acompanhantes juntos

**Por quê:** F17 (dois cortes no mesmo nome), F18 (arquivo parcial com nome final), F20 e Bug 9 (renomear separa MKV, legenda e capítulos), #132 item 2 (nomes reservados do Windows).

1. **Nome livre** escolhido de forma atômica: criar o arquivo com `O_CREAT | O_EXCL` dentro de uma trava, nunca "ver se existe e depois gravar".
2. **Gravar em arquivo temporário na mesma pasta** (`<nome>.parcial.mkv`, `.tmp`) e trocar com `os.replace` só no sucesso; apagar o temporário em qualquer falha. O `release_updater.py` (`.part`) e o `upsert_env` já fazem isso e servem de modelo.
3. **Arquivos que andam juntos** (MKV, `.srt`, ` - capitulos.txt`) são renomeados juntos e recebem o mesmo sufixo.
4. **Todo nome vindo de usuário ou de IA** passa por `sanitize_filename`.
5. Nunca usar `-y` do FFmpeg num caminho que pode já existir com conteúdo de outra pessoa.

### 4.3 FFmpeg, FFprobe e outros processos

**Por quê:** F9 (argumento começando com hífen), F19 (corte rápido sem som), F21 (15 chamadas sem tempo limite).

1. **Sempre `timeout=`** em `subprocess.run`. Para inspeção (`ffprobe`), 60 s; para gravação, um limite proporcional à duração do trecho.
2. **Valor de opção junto da opção:** `f"--game={valor}"`, nunca `"--game", valor`, porque um valor que começa com `-` vira outra opção.
3. **Nunca `shell=True`** (hoje não há nenhum no pacote `app`; mantenha assim).
4. **Lista de argumentos**, nunca texto montado.
5. Em corte sem recodificar, lembre que o vídeo só começa num **quadro-chave**: qualquer faixa recodificada (áudio com filtro) precisa começar no mesmo instante.
6. No Windows, processos sem janela usam `CREATE_NO_WINDOW` com `getattr(subprocess, "CREATE_NO_WINDOW", 0)`, para o código continuar rodando no Linux da CI.

### 4.4 Codificação de texto

**Por quê:** F26. O instalador lia o `.env` como ANSI e gravava como UTF-8; uma pasta com "João" virava texto ilegível.

1. **Python:** todo `open`, `read_text` e `write_text` de texto com `encoding="utf-8"`; JSON com `ensure_ascii=False` quando for lido por pessoas. O código atual já segue isso; mantenha.
2. **PowerShell (instalador):** todo `Get-Content` e `Set-Content` com `-Encoding`. O instalador roda no **Windows PowerShell 5.1**, que tem padrões diferentes do PowerShell 7.
3. **`.env`:** UTF-8 **sem BOM** (um BOM gruda na primeira chave).
4. **Fim de linha:** o `.gitattributes` fixa `.bat` em CRLF e o resto em LF. Não altere fins de linha de arquivos que o PR não muda; se o Git mostrar um `.bat` modificado sem você ter mexido, não o inclua no commit.
5. Teste com acento, cedilha, emoji e espaço no **nome do arquivo e no caminho**.

### 4.5 Erros: mensagem simples para a tela, detalhe para o log

**Por quê:** F27 (erro inesperado vira "Erro 500" sem log) e a revisão de mensagens do documento 12.

1. **Nunca** devolver o texto da exceção ao usuário (`detail=f"...: {e}"`) em erro de sistema. Passe por `friendly_errors.explain` ou `friendly_text`, que já reconhecem disco cheio, arquivo em uso, placa sem memória, FFmpeg ausente e outros.
2. O **detalhe técnico vai para o log** (com traceback), não para a tela.
3. **Nunca gravar** no log o corpo de uma requisição, cabeçalhos com `X-Banido-Token` ou chaves de API. O relatório de problema (F3) tem uma varredura de vazamento; um teste novo que grave log deve passar por ela.
4. Mensagem de erro com **o que fazer**: "Clique em Atualizar lista", "Feche o player de vídeo", "Libere espaço no disco E:".
5. Sem jargão na tela: "trabalho" em vez de "job", "gravação" em vez de "MKV" quando o formato não importa.

### 4.6 Estado guardado: gravar com segurança e restaurar com cuidado

**Por quê:** F12 (checkpoint ignora a configuração), F13 (`settings.json` sem gravação atômica), F28 (restaurar backup traz de volta a fila).

1. Arquivos de estado (`settings.json`, checkpoints) gravados em temporário e trocados com `os.replace`.
2. Conexão com o banco sempre fechada (`try/finally` ou `with`).
3. **Checkpoint** guarda tudo que muda o resultado (modelo, idioma, glossário), não só o arquivo de entrada.
4. **Restaurar** devolve dados (vozes, histórico), não **intenções em andamento** (fila, horário, "desligar ao terminar"). Ao criar uma chave nova no banco, pergunte: ela deve voltar numa restauração?
5. Migração de banco nova também roda na restauração de backup (o #134 garante isso para as atuais).

### 4.7 Dados de fora: conferir antes de usar

**Por quê:** F23 (tempo `inf` derruba os capítulos), F24 (segmento `None`), #125 (IA com tipos errados).

1. Tudo que vem da IA passa por `normalize_ai_data` antes de chegar a qualquer outra função.
2. Número vindo de fora é conferido com `math.isfinite`.
3. Item de lista vindo de fora é conferido com `isinstance` antes de `.get`.
4. Os testes de propriedades (Hypothesis, `tests/test_propriedades.py`) são o lugar para provar isso: acrescente uma estratégia quando criar uma função que recebe dados de fora.

## 5. Interface (HTML, CSS e JavaScript)

1. Chamadas ao servidor pelo `api()` comum (hoje há sete cópias nos arquivos da raiz de `app/static/`; a unificação é o item 43 do backlog). Nunca `await res.json()` sem tratar resposta que não é JSON (F27).
2. Nenhum valor vindo do servidor entra em `innerHTML` sem escape; o teste `tests/test_innerhtml_seguro.py` confere.
3. Ao mudar um `.js` ou `.css`, aumente o `?v=N` correspondente no `index.html` (até existir cache-busting automático, Qualidade 15), senão os amigos continuam com o arquivo antigo depois de atualizar.
4. Toda requisição que muda algo manda o cabeçalho `X-Banido-Token`.
5. Texto novo na tela segue a seção 4.5.

## 6. Commits, branches e PRs

1. **Branch:** `tipo/descricao-curta` (por exemplo, `fix/cortes-nome-reservado`). Nada de prefixos com nome de ferramenta.
2. **Commit:** `tipo(área): descrição em português`, no imperativo ou presente, como no histórico:
   1. `fix(cortes): ...`, `feat(ui): ...`, `refator: ...`, `docs: ...`, `test: ...`.
   2. Cite a issue quando houver: `(#132)`.
3. **Título do PR em linguagem simples:** desde o PR #144, os títulos dos PRs aparecem na lista de mudanças do painel de atualização que os amigos veem. "Cortes com o mesmo nome não se sobrescrevem mais" é melhor que "fix: race em _unique_path".
4. **Descrição do PR** no formato do modelo do documento 16 (O que é, O que muda, Verificação, Como testar no Windows).
5. **PRs pequenos**, um assunto por PR, e o Matheus faz o merge.
6. Nada de coautoria automática, assinatura de ferramenta ou rodapé gerado nos commits e PRs.

## 7. Testes

1. **Onde:** `tests/test_<assunto>.py`, em português como os atuais.
2. **Sem GPU:** a CI não instala torch, Whisper nem SpeechBrain. Use dublês (os testes de `test_fronteiras_importacao.py` garantem que o painel não carrega a GPU ao abrir).
3. **FFmpeg real quando o assunto é arquivo:** gere um vídeo sintético curto com FFmpeg (padrão de teste, tons em 6 faixas) e pule o teste se o FFmpeg não existir, como faz `test_clip_verify.py`.
4. **Corrida:** para travas e nomes de arquivo, um teste com várias threads (o E-02 tem o modelo).
5. **O que só o Windows mostra** (suspensão, arquivo em uso, PowerShell 5.1, maiúsculas em nomes): registre no PR um passo de "Como testar no Windows", seguindo o plano W-01 a W-16 do documento 10.

## 8. Dependências

1. Toda dependência nova com **faixa de versão** (`>=x,<y`), em `requirements.txt` e, se for usada nos testes, em `requirements-dev.txt` também (as duas listas precisam andar juntas; hoje o `pillow` está limitado nas duas).
2. `torch` e `torchaudio` são travados pelo atualizador para não trocar a versão CUDA; não mexa nessas linhas sem testar a atualização (W-02).
3. Rode `pip-audit -r requirements.txt` quando mexer em dependências e cole o resultado no PR.
4. Nada que exija conta, chave ou aceite de termos em site de terceiros para funcionar (fere o princípio 1).

## 9. Onde está cada coisa

| Assunto | Onde |
|---|---|
| Arquitetura | `docs/ARCHITECTURE.md` |
| Instalação dos amigos | `docs/INSTALACAO_AMIGOS.md` |
| Erros em linguagem simples | `app/friendly_errors.py` |
| Travas de processamento | `app/worker_control.py` (e `app/busy.py`, depois do E-01) |
| Pausa com jogo e OBS | `app/game_guard.py` |
| Impedir suspensão | `app/keep_awake.py` |
| Atualizador | `app/updater.py` (git) e `app/release_updater.py` (instalador) |
| Instalador | `installer/` (PowerShell 5.1 e Inno Setup) |
| Diagnóstico técnico e backlog | `docs/diagnostico-2026-12/` |
