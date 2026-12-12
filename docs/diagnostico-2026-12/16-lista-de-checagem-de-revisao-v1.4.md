---
titulo: Lista de checagem de revisão de PR e modelo de descrição
versao: 1.4
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (release v1.1); padrões de erro das rodadas v1.0 a v1.3 do diagnóstico
situacao: proposta; nenhum arquivo do repositório fora desta pasta foi criado ou alterado
---

# Lista de checagem de revisão — v1.4

## 1. Para que serve

Quem revisa um PR do Banido Studio, seja o Matheus ou outra pessoa, passa por esta lista antes de aprovar. Ela é curta de propósito: **nove blocos**, sendo um geral, sete para as famílias de erro que o diagnóstico encontrou e um para a interface. Cada item cita o achado que o motivou.

**Analogia:** é a lista do piloto antes da decolagem. Os itens não são teoria; cada um está ali porque alguém já esqueceu dele.

**Como usar:** nem todo bloco vale para todo PR. Um PR que só mexe em texto da tela passa pelos blocos G, 5 e 8. Marque "não se aplica" e siga.

## 2. Lista

### G. Geral (todo PR)

- [ ] O PR resolve **uma coisa** e o título diz qual, em **linguagem simples** (o título aparece no painel de atualização dos amigos desde o #144).
- [ ] A CI passou: `mypy app`, `ruff check app tests`, `node --check`, `pytest` com cobertura de 55% ou mais.
- [ ] Há teste novo para o comportamento novo ou corrigido, e ele **falha sem a mudança**.
- [ ] A descrição tem "Como testar no Windows" quando o comportamento depende do Windows.
- [ ] Nada exige configuração manual dos amigos.
- [ ] Não contraria as decisões registradas (YouTube só à mão, sem Shorts, sem monetização, assinatura adiada).
- [ ] O commit não traz arquivo alterado só por fim de linha (por exemplo, um `.bat`).

### 1. Travas e trabalho longo (F10, F11, F22, F25)

- [ ] Operação longa nova **se registra** como "ocupada".
- [ ] Ação que encerra, reinicia, substitui ou apaga **consulta** a verificação de "ocupado" e responde 409 com o que está rodando e o que fazer.
- [ ] Operação longa nova usa `stay_awake()`.
- [ ] Laço sobre vários vídeos pausa com jogo ou gravação (`wait_while_paused`).
- [ ] Ação de energia (desligar, suspender) espera tudo que estiver gravando.

### 2. Arquivos (F17, F18, F20, Bug 9, #132)

- [ ] Nome livre reservado de forma atômica, sem "conferir e depois gravar".
- [ ] Gravação em arquivo temporário e `os.replace` só no sucesso; temporário apagado na falha.
- [ ] MKV, legenda e capítulos andam juntos quando um deles muda de nome.
- [ ] Nome vindo de usuário ou de IA passa por `sanitize_filename`.
- [ ] Testado com acento, cedilha, emoji e espaço no nome e no caminho.

### 3. FFmpeg e processos (F9, F19, F21)

- [ ] Todo `subprocess.run` tem `timeout=`.
- [ ] Opção e valor juntos (`--opcao=valor`).
- [ ] Sem `shell=True`; argumentos em lista.
- [ ] Corte sem recodificar: todas as faixas começam no mesmo instante (quadro-chave).
- [ ] `CREATE_NO_WINDOW` com `getattr(..., 0)`, para rodar também no Linux da CI.

### 4. Codificação (F26)

- [ ] Python: `encoding="utf-8"` em todo arquivo de texto.
- [ ] PowerShell: `-Encoding` em todo `Get-Content` e `Set-Content` (o instalador roda no PowerShell 5.1).
- [ ] `.env` em UTF-8 sem BOM.

### 5. Erros e logs (F27, documento 12)

- [ ] Nenhum erro de sistema devolve o texto da exceção à tela; passa por `friendly_errors`.
- [ ] A mensagem diz **o que fazer**, sem jargão ("trabalho", não "job").
- [ ] O detalhe técnico e o traceback vão para o log.
- [ ] Nada de corpo de requisição, token ou chave de API no log.
- [ ] No JavaScript, a chamada usa o `api()` comum e trata resposta que não é JSON.

### 6. Estado guardado (F12, F13, F28)

- [ ] Arquivo de estado gravado em temporário e trocado com `os.replace`.
- [ ] Conexão com o banco fechada em `finally` ou `with`.
- [ ] Checkpoint novo guarda tudo que muda o resultado.
- [ ] Chave nova no banco: decidido se ela **volta** numa restauração de backup (dados sim, intenções em andamento não).
- [ ] Migração nova também roda ao restaurar backup.

### 7. Dados de fora (F23, F24, #125)

- [ ] Dados da IA passam por `normalize_ai_data`.
- [ ] Números de fora conferidos com `math.isfinite`; itens de lista com `isinstance`.
- [ ] Estratégia nova no teste de propriedades quando a função recebe dados de fora.

### 8. Interface (quando mexe em `app/static`)

- [ ] Nada vindo do servidor em `innerHTML` sem escape (o teste `test_innerhtml_seguro.py` passa).
- [ ] `?v=N` aumentado no `index.html` para cada `.js` e `.css` alterado.
- [ ] Requisição que muda algo envia `X-Banido-Token`.

## 3. Itens que podem virar teste automático

Algumas checagens acima podem ser feitas pela CI, o que tira o peso da revisão. Proposta, cada uma como um teste pequeno:

| Checagem | Teste proposto | Já especificado em |
|---|---|---|
| `subprocess.run` com FFmpeg/FFprobe sem `timeout=` | Varredura da árvore sintática do pacote `app` | E-05, teste 5.1 |
| `Get-Content` sem `-Encoding` | Expressão regular sobre os `.ps1` do instalador | E-06, teste 5.1 |
| `HTTPException(status_code=500, detail=f"...{e}")` | Varredura da árvore sintática das rotas: `detail` de 500 não pode ser f-string com a exceção nem `str(e)` | **Novo** (documento 12, U-01) |
| `await res.json()` fora do `api()` comum | Expressão regular sobre `app/static/js/*.js`, com lista de exceções que encolhe | **Novo** (item 43 do backlog) |
| `innerHTML` sem escape | `tests/test_innerhtml_seguro.py` | Já existe (#115) |
| Faixa de dependência diferente entre `requirements.txt` e `requirements-dev.txt` | Comparar as linhas dos pacotes presentes nas duas listas | **Novo** (ver seção 5) |
| `.js` ou `.css` alterado sem `?v=N` novo | Dispensável quando o cache-busting automático (Qualidade 15) existir | Qualidade 15 |

## 4. Modelo de descrição de PR (proposta para `.github/pull_request_template.md`)

O modelo segue o formato que os PRs recentes já usam (por exemplo, o #144).

```markdown
## O que é
<Uma ou duas frases, em linguagem simples, sobre o que muda para quem usa.>

## O que muda
1. `<arquivo>`: <o que mudou e por quê>.
2. Testes: <o que os testes novos provam>.

## Achado ou issue
Fecha #<n>. Especificação: <E-xx do diagnóstico, se houver>.

## Limite conhecido
<O que ficou de fora de propósito, ou "Nenhum".>

## Verificação
- [ ] `mypy app`
- [ ] `ruff check app tests`
- [ ] `node --check` nos `.js` alterados
- [ ] `pytest -q` (<n> testes)

## Como testar no Windows
1. <Passo>
2. <Resultado esperado>

## Lista de checagem
Blocos da lista de revisão que se aplicam: <G, 1, 2...>.
```

## 5. Achado durante esta frente

Ao comparar as listas de dependências para a seção 8 do guia (documento 15), apareceu um detalhe que a especificação **E-15** (`pillow <14`) não cobria: o limite `pillow>=10.2.0,<13.0.0` está em **`requirements.txt` e também em `requirements-dev.txt`**. A CI instala só o segundo, então mudar apenas o primeiro deixaria a CI testando a versão antiga. O PR do E-15 precisa mudar as duas linhas. A correção está registrada na errata do leia-me v1.4, sem alterar o documento 09 já entregue.

## 6. Histórico

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.4 | 2026-12-12 | Matheus Alves de Souza | Primeira versão: lista em nove blocos, testes automáticos propostos e modelo de descrição de PR |
