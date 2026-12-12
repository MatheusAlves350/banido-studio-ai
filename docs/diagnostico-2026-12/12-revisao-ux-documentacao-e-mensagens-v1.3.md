---
titulo: Revisão de experiência de uso, documentação do usuário e mensagens de erro
versao: 1.3
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (igual à release v1.1)
situacao: documento de análise; nenhum texto do programa ou do repositório foi alterado
---

# Revisão de UX, documentação e mensagens de erro — v1.3

## 1. Escopo e método

O público do Banido Studio são **cerca de três amigos leigos**, com PCs mais fracos que o do Matheus. Para eles, o programa é o que aparece na tela e o que está escrito no guia de instalação. Esta revisão leu, com esse leitor em mente:

1. O `README.md` e os guias `docs/INSTALACAO_AMIGOS.md` e `docs/DESINSTALAR.md`.
2. **Todas as mensagens de erro** que as rotas do servidor devolvem (`detail=` em `app/routers`): 93 textos diferentes.
3. A tabela de erros em linguagem simples do **E6** (`app/friendly_errors.py`, 19 tipos) e **onde ela é usada**.
4. Os fluxos que os achados F25 a F28 tocam: salvar configurações, atualizar, restaurar backup, lote de cortes.

**Analogia:** o programa já tem um bom "intérprete" (a tabela do E6), mas ele só trabalha em uma sala (os erros de processamento). Nas outras salas, o usuário ainda ouve a língua técnica.

Cada sugestão tem um código **U-xx** e entra no backlog (documento 11, item 50).

## 2. Mensagens de erro

### 2.1 O que está bom

1. A tabela do E6 é clara e sempre diz **o que aconteceu** e **o que fazer**; ela já reconhece placa sem memória, disco cheio, arquivo em uso, FFmpeg ausente, porta ocupada, chave de IA inválida, limite da IA e rede.
2. A maioria das mensagens de validação das rotas já é boa: "O fim do corte precisa ser maior que o início.", "Esta gravação ainda não tem capítulos. Analise o vídeo com a IA primeiro.", "A legenda mudou desde que foi aberta. Recarregue o vídeo e tente de novo."
3. Nenhuma rota usa `alert()` nem `confirm()` do navegador; os avisos são do próprio painel.

### 2.2 O que falta

1. **A tabela do E6 só é usada em três lugares:** erros de processamento do vídeo (`routers/videos.py`, `routers/processing.py`), itens da fila (`queue_manager`) e notificações. **Nenhuma rota** passa os seus erros por ela.
2. **Vários pontos das rotas repassam o texto da exceção** (`detail=f"...: {e}"` ou `detail=str(e)`). Onde a exceção é uma validação do próprio programa (`ValueError` com texto já escrito em português), isso é aceitável. O problema são os **erros 500 de sistema**: salvar o glossário (`glossary.py:32`), salvar capítulos (`media.py:271`), ler o OBS (`obs.py:32`), abrir a janela de pastas e gravar o `.env` (`setup.py:70/93`, `env_settings.py:50/65`), o diagnóstico (`diagnostics.py:55`) e a resposta da IA (`ai.py:82`). No Windows em português, o usuário vê algo como "Não consegui gravar o arquivo .env: [Errno 13] Permission denied: 'C:\\Users\\…\\.env'".
3. **Erros inesperados** (sem `try`) viram "Internal Server Error" em texto puro (F27), e o painel mostra "Erro 500" ou "SyntaxError".

### 2.3 Propostas

| Código | Proposta | Esforço |
|---|---|---|
| **U-01** | Função única `erro_amigavel(exc, contexto)` em `friendly_errors` que devolve "contexto + o que aconteceu + o que fazer" e grava o técnico no `servidor.log`. Usar nos erros 500 de sistema listados em 2.2, mantendo as validações que já têm texto próprio. Exemplo: "Não deu para salvar as configurações. O Windows não deixou o programa mexer em um arquivo, porque ele está em uso. Feche o OBS, o player de vídeo…" | Baixo; mesmo PR do E-07 ou logo depois |
| **U-02** | Reescrever as mensagens sem "o que fazer" (tabela 2.4). | Mínimo |
| **U-03** | Tirar jargão das mensagens que chegam ao usuário: "Job" vira "trabalho", "MKV" vira "gravação" (onde o formato não importa), "webhook" ganha a explicação "link de aviso do Discord". | Mínimo |
| **U-04** | Mensagens em `routers/ai.py` (por exemplo, a linha 229) e uma opção da lista de motores usam o **nome comercial de um serviço de IA de terceiros** para o fluxo de "copiar o prompt e colar a resposta". Sugestão: chamar o fluxo de **"IA pelo navegador (copiar e colar)"**, que descreve o que o usuário faz e funciona com qualquer serviço. É uma decisão do Matheus (D-12 no documento 11). | Mínimo |

### 2.4 Mensagens a reescrever

| Onde | Texto atual | Texto proposto |
|---|---|---|
| `routers/media.py` (5 rotas) e `routers/voices.py` | "Arquivo MKV não encontrado no disco" | "A gravação não está mais na pasta. Se você moveu ou renomeou o arquivo fora do programa, clique em **Atualizar lista**." |
| `routers/processing.py:277` | "Job não encontrado no histórico" | "Esse trabalho não está mais no histórico. Atualize a página." |
| `routers/media.py:203` | "Fila de cortes não encontrada" | "Essa fila de cortes não existe mais (ela termina quando o programa reinicia). Os cortes já prontos estão na pasta de cortes." |
| `routers/media.py:211` | "Nenhuma fila em andamento com este código" | "Essa fila de cortes já terminou ou foi cancelada." |
| `ai.py`, `videos.py`, `processing.py`, `voices.py`, `media.py` (10 pontos) | "Vídeo não encontrado" | "Esse vídeo não está mais na biblioteca. Clique em **Atualizar lista**." |
| `routers/ai.py` e `routers/voices.py` | "Dados de transcrição não encontrados" / "…ainda não transcrito" | "Este vídeo ainda não foi transcrito. Clique em **Processar** primeiro." |
| `routers/settings.py:79` | "Provedor desconhecido. Use 'gemini' ou 'nvidia'." | "Escolha Gemini ou NVIDIA para refazer o título." |
| `routers/update.py:41` | "Não é possível reiniciar o servidor enquanto há 1 processamento(s) em andamento…" | "O programa não pode reiniciar agora porque um vídeo está sendo processado. Suas configurações já foram salvas e passam a valer quando você reiniciar depois." (ver U-06) |

## 3. Fluxos de uso

### 3.1 Salvar configurações reinicia o programa sem olhar o que está rodando (U-05 e U-06)

1. **Hoje:** em "Configurações avançadas" e no assistente de primeira abertura, "Salvar" grava o `.env` e, em seguida, chama o reinício (`app/static/env-settings.js:188`, `app/static/setup.js:141`). Durante um lote de cortes ou uma atualização, o reinício acontece mesmo assim (F25).
2. **Depois do E-01**, o reinício passará a ser recusado nesses casos. Sem ajuste na tela, o usuário verá a recusa em vermelho logo depois de "Salvando…" e pode achar que **nada foi salvo**, embora o `.env` já esteja gravado.
3. **U-05:** antes de salvar, se `GET /api/update/status` (ou uma rota nova de "ocupado") indicar trabalho em andamento, a tela avisa: "Há uma fila de cortes em andamento. Salvar agora reinicia o programa só quando ela terminar. Salvar mesmo assim?"
4. **U-06:** se o reinício for recusado (409), a tela mostra em **verde** "Configurações salvas." e, abaixo, "O programa reinicia para aplicar quando terminar o que está rodando. Clique em **Reiniciar agora** depois." com o botão.

### 3.2 Lote de cortes some depois de um reinício (U-07)

1. O lote de cortes vive só na memória (`cut_batch._JOBS`). Se o programa reiniciar (por atualização, por salvar configurações ou por queda), a tela de progresso passa a responder "Fila de cortes não encontrada", sem dizer o que foi feito.
2. **U-07:** guardar no banco, ao fim de cada item, uma linha simples (vídeo, título, resultado, caminho) e, ao abrir o vídeo de novo, mostrar "Da última fila de cortes: 5 de 8 prontos; 3 não foram feitos" com o botão "Refazer os que faltaram". Esforço baixo a médio; depende do E-01 para não acontecer com frequência.

### 3.3 Sete cópias da função de chamar o servidor (U-08)

1. Há **sete funções `api()`** quase iguais nos arquivos da raiz de `app/static/` (`backup.js`, `fila.js`, `env-settings.js`, `avisos.js`, `updater.js`, `obs.js`, `setup.js`), além do envoltório de `fetch` em `js/api.js`, e **48 chamadas diretas a `res.json()`** nos módulos de `app/static/js/`. Cada uma trata erro de um jeito; algumas mostram "Erro 500", outras "SyntaxError".
2. **U-08:** uma única função `api()`, ao lado do envoltório de `js/api.js`, que entenda resposta em texto e em JSON, mostre a mensagem do servidor e, para listas de validação (erro 422), junte os textos em vez de mostrar "[object Object]". Os arquivos da raiz de `static/` passam a usá-la. Item 43 do backlog.

### 3.4 Outros pontos observados

1. **U-09 — Assistente cria pasta digitada errada:** `first_run.validate_folder` cria qualquer pasta válida sem perguntar. Sugestão: "A pasta E:\BanidoStudo\data não existe. Ela será criada quando você salvar." (seção 5 do documento 11).
2. **U-10 — Conferência sempre amarela no corte rápido:** resolvida pelo E-03; até lá, o aviso diário ensina o usuário a ignorar avisos amarelos, o que é o pior efeito para um leigo.
3. **U-11 — Textos do tour** (`app/static/tour.js`) aguardam a revisão do Matheus (D-8 no documento 11).

## 4. README

### 4.1 Problemas encontrados

1. **Ordem para o leitor errado:** a primeira tela é uma lista técnica de recursos ("`Beam Size 5`, `word_timestamps=True`", "`ECAPA-TDNN`", "`num_ctx`"). O amigo leigo que chega pelo link precisa rolar até a quarta seção para saber como instalar.
2. **Desatualizado:**
   1. "Principais Recursos **(v1.0)**": a versão atual é a **v1.1** (release de 10/12).
   2. "Suíte automatizada com **287** testes": hoje são **398**.
   3. O comando de lint da seção de testes (`ruff check … --select E9,F63,…`) não é o que a CI roda: a CI roda `ruff check app tests` com as regras do `pyproject.toml` e `mypy app`.
   4. O `CHANGELOG.md` só vai até a **1.0.0**; a 1.1 está documentada apenas no projeto (backlog, item 34).
3. **Faltam para o leigo:** o que fazer quando algo dá errado ("Relatar um problema"), onde ficam os dados, como desinstalar (o `docs/DESINSTALAR.md` existe, mas o README não aponta para ele) e o aviso de que a primeira transcrição baixa cerca de 3 GB.
4. **Segurança:** a seção não menciona o **modo rede** (painel acessível por outros PCs com `BANIDO_ACCESS_PASSWORD`) como algo a usar com cuidado.
5. **Nome comercial de terceiro** como nome de motor (ver U-04).

### 4.2 Estrutura proposta (U-12)

Duas camadas no mesmo arquivo, sem apagar o conteúdo técnico:

1. **"Para quem vai usar"** (cabe numa tela): o que o programa faz em 4 linhas; **Instalar** (3 passos, com o aviso do SmartScreen); **Primeiro uso** (assistente, chave grátis do Gemini pela própria tela, primeira transcrição baixa ~3 GB); **Atualizar** (botão Versão); **Deu problema?** (botão "Relatar um problema" e para quem enviar); **Desinstalar** (link).
2. **"Para quem desenvolve"**: a lista de recursos atual (atualizada para a v1.1), instalação manual, variáveis do `.env`, estrutura do projeto, testes com os comandos reais da CI.

Esforço: baixo (só texto). Sugestão: um PR só de documentação, junto com o changelog da 1.1 (item 34 do backlog).

## 5. Guia `docs/INSTALACAO_AMIGOS.md`

### 5.1 Trechos que ficaram para trás (U-13)

| Trecho | Situação hoje | Proposta |
|---|---|---|
| "Para escolher onde ficam as gravações e os cortes, **edite o arquivo** `%LOCALAPPDATA%\BanidoStudio\codigo\.env`" | Desde o D2 e o assistente de primeira abertura, isso se faz pela tela **Configurações avançadas**. Mandar o leigo editar o `.env` contraria o princípio "nada de configuração manual". | "Para mudar as pastas, abra **Configurações → Configurações avançadas** no painel." |
| "Atualizar: baixe o instalador novo e execute-o de novo" | O painel já atualiza com um clique pelo botão **Versão** (atualizador por release). | "Quando houver versão nova, o botão **Versão** do painel avisa; clique em **Atualizar**. Reinstalar por cima continua funcionando." |
| "Observação: o atualizador por git (PR #2) não funciona nesta instalação…" | Desatualizado: a instalação pelo `.exe` tem atualizador próprio. | Remover. |
| "As chaves de IA (Gemini, NVIDIA) podem ser colocadas pela tela de Configurações" | Correto, mas não diz que a do Gemini é **gratuita** e que a própria tela tem o link. | "A chave do Gemini é gratuita; a tela de Configurações mostra onde pegá-la." |

### 5.2 O que acrescentar (U-14)

1. **Problemas comuns depois de instalar:** "o painel não abre" (porta ocupada: feche a janela anterior), "a transcrição está muito lenta" (sem placa NVIDIA ou driver antigo; o quadro "Seu computador está pronto?" da tela inicial mostra isso), "o OBS está gravando e o programa pausou" (é de propósito; botão "Continuar mesmo assim").
2. **Como pedir ajuda:** botão "Relatar um problema", o que vai no arquivo gerado (conferir com `collect_logs` antes de escrever) e para quem mandar.
3. **Conferir o OBS:** apontar para a tela do OBS no painel (E5), que confere as faixas de áudio.
4. **Desinstalar:** link para `docs/DESINSTALAR.md`.

## 6. Prioridade

| Código | Item | Prioridade | Observação |
|---|---|---|---|
| U-05, U-06 | Salvar configurações sem susto | P0, junto do E-01 | Sem isso, o E-01 cria uma confusão nova |
| U-01, U-02, U-03 | Mensagens das rotas em linguagem simples | P1 | Um PR, depois do E-07 |
| U-13, U-14 | Guia dos amigos atualizado | P1 | Só texto; é o primeiro documento que eles leem |
| U-12 | README em duas camadas | P2 | Junto do changelog da 1.1 |
| U-08 | `api()` única no frontend | P2 | Item 43 do backlog |
| U-07 | Lote de cortes lembrado depois de reiniciar | P3 | Depois do E-01 |
| U-04 | Nome neutro para o fluxo de copiar e colar | Decisão D-12 | — |
| U-09, U-10, U-11 | Assistente, conferência amarela, tour | Ver backlog | Já cobertos por outros itens |
