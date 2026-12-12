---
titulo: Textos prontos de issues para os achados ainda sem issue
versao: 1.4
data: 2026-12-12
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
base-analisada: main @ 8470dcc (igual à release v1.1); issues abertas conferidas em 12/12/2026
situacao: rascunhos; nenhuma issue foi aberta, editada ou fechada no GitHub
---

# Textos prontos de issues — v1.4

## 1. Para que serve

Cada bloco abaixo é o texto de **uma issue**, pronto para copiar e colar no GitHub quando o Matheus decidir abri-la. **Nada foi aberto.** O formato segue o das issues que já existem no repositório (#128, #132): **Resumo**, **Como reproduzir**, **Efeito**, **Critério de aceite** e **Referências**.

**Analogia:** é como deixar os ofícios já redigidos na pasta. Assinar e protocolar continua sendo decisão de quem responde por eles.

### 1.1 O que ficou de fora, e por quê

| Achado | Motivo |
|---|---|
| Bug 6 (nomes reservados do Windows) | Já é o item 2 da **#132** |
| Bug 12 (suspender pode hibernar; subpastas do OBS) | Já são os itens 3 e 4 da **#132** |
| Limite de tokens da transcrição | Já é a **#128** (parcialmente resolvida, ver documento 07) |
| Versões das bibliotecas de GPU | Já é a **#127** |
| A1, A3, A4, F2, F5, E7, B1, D1, A7 | Já têm escopo no roteiro do projeto original; a issue, se o Matheus quiser, sai de lá |
| YouTube por API, Shorts, monetização, assinatura do instalador (E1) | Descartados ou adiados por decisão registrada |

### 1.2 Convenções

1. **Código:** `I-xx` neste documento; o achado de origem vem entre parênteses.
2. **Rótulos sugeridos:** só rótulos que **já existem** no repositório (`bug`, `enhancement`, `refatoração`, `documentation`, `área: backend`, `área: cortes`, `área: desempenho`, `área: ia`, `área: operação`, `área: transcrição`, `área: ux`, `good first issue`).
3. **Gravidade:** escala do documento 02 (alta, média, baixa).
4. **Corpo da issue:** sem rodapé, sem assinatura automática e sem menção a ferramentas usadas na análise.
5. **Mesmo PR:** quando duas issues são resolvidas pela mesma especificação, os dois textos dizem isso, para que o PR feche as duas com `Closes #a, closes #b`.

### 1.3 Duas formas de abrir

1. **Uma issue por achado (este documento):** 28 issues. Rastreia melhor, mas enche a lista.
2. **Uma issue por PR (alternativa):** juntar as issues que apontam para a mesma especificação. Ficam 23: I-02, I-03 e I-04 viram uma ("Programa ocupado"); I-10 e I-11 viram uma ("Arquivo do corte"); I-16 e I-17 viram uma ("Valores inválidos"); I-05 e I-21 viram uma ("Checkpoint e limpeza"). Recomendo esta forma, por combinar com a regra de PRs pequenos e por não lotar a lista de issues.

### 1.4 Índice

| Código | Título curto | Gravidade | Especificação | Prioridade no backlog (doc. 11) |
|---|---|---|---|---|
| I-01 | Jogo com hífen derruba o worker (F9) | Média-baixa | E-10 | P2 |
| I-02 | Cortes fora da checagem de "ocupado" (F10) | Média-alta | E-01 | P0, item 1 |
| I-03 | Fila ignora atualização em andamento (F11) | Média | E-01 | P0, item 1 |
| I-04 | Reiniciar, atualizar ou desligar no meio de cortes ou de atualização (F25) | Média-alta | E-01 | P0, item 1 |
| I-05 | Checkpoint ignora modelo, idioma e glossário (F12) | Baixa-média | E-12 | P2 |
| I-06 | `settings.json` sem gravação atômica e conexões sem `finally` (F13) | Baixa-média | E-13 | P3 |
| I-07 | Endurecimento do painel no modo rede (F14) | Média | E-14 | P2 |
| I-08 | Atualização por git não volta atrás se o `pip` falhar (F15) | Média | E-18 | P3 |
| I-09 | `pillow <13` impede correções de segurança (F16) | Média | E-15 | P2 |
| I-10 | Dois cortes com o mesmo título se sobrescrevem (F17) | Média | E-02 | P0, item 2 |
| I-11 | Corte que falha deixa arquivo parcial (F18) | Média | E-02 | P0, item 2 |
| I-12 | Corte rápido começa sem som e a conferência sai sempre amarela (F19) | Média | E-03 | P1 |
| I-13 | Renomear pareia o MKV com a legenda errada e deixa os capítulos para trás (F20, Bug 9) | Média | E-04 | P1 |
| I-14 | FFmpeg e FFprobe sem tempo limite (F21) | Média | E-05 | P2 |
| I-15 | Lotes não pausam durante o jogo nem a gravação (F22) | Média | E-09 | P1 |
| I-16 | Tempo `inf` ou duração `nan` derruba os capítulos (F23) | Baixa | E-17 | P2 |
| I-17 | Segmento nulo derruba a lista de participantes (F24) | Baixa | E-17 | P2 |
| I-18 | Instalador corrompe pasta com acento no `.env` (F26) | Média | E-06 | P0, item 3 |
| I-19 | Erro inesperado vira "Erro 500" e não fica em log (F27) | Média | E-07 | P1 |
| I-20 | Restaurar backup ressuscita a fila e o "desligar ao terminar" (F28) | Média | E-08 | P1 |
| I-21 | Logs acumulam sem limite (F29) | Baixa | E-12 | P2 |
| I-22 | Prévia de áudio toca o trecho errado (C6) | Baixa | E-11 | P2 |
| I-23 | Editor do `.env` troca `#` e apóstrofo por espaço (Bug 8) | Baixa | E-16 | P2 |
| I-24 | Workers continuam vivos depois que o servidor fecha (risco 4) | Média | E-19 | P3 |
| I-25 | `pip-audit` e Dependabot na CI (Qualidade 14) | — | — | Ver doc. 11 |
| I-26 | Cache-busting automático do frontend (Qualidade 15) | — | — | Ver doc. 11 |
| I-27 | Modo Simples em 3 PRs (E9) | — | — | P2 |
| I-28 | Ícone na bandeja e pasta monitorada (E10, E11) | — | — | P3 |

Os itens de UX e documentação do documento 12 (U-01 a U-14) não estão aqui: eles cabem melhor como **parte do PR** que os motiva (U-05 e U-06 estão no critério de aceite da I-04) ou como um PR só de texto, que dispensa issue.

---

## 2. Correções P0

### I-02 — Cortes fora da checagem de "ocupado" (F10)

**Título:** Cortes em andamento não contam como "ocupado": renomear e normalizar o mesmo vídeo no meio do lote
**Rótulos:** `bug`, `área: cortes`, `área: backend`
**Gravidade:** média-alta

```markdown
## Resumo
O lote de cortes roda numa thread do servidor (`cut_batch._JOBS`) e o corte avulso roda dentro da própria requisição (`routers/media.py`). As travas `_ensure_not_busy` e `_launch_worker_locked` (`app/worker_control.py`) só olham `ACTIVE_PROCESSES`, que lista workers. Nenhum dos dois cortes é visto.

## Como reproduzir
1. Abrir um vídeo com vários destaques e iniciar "Cortar todos".
2. Enquanto o lote roda, renomear o mesmo vídeo ou mandar normalizar o áudio.
3. A ação é aceita.

## Efeito
O MKV é renomeado ou substituído (`os.replace`) com o FFmpeg lendo o arquivo. No Windows, `PermissionError`; nos outros casos, cortes que falham ou saem de outro arquivo.

## Critério de aceite
- [ ] Com um lote de cortes rodando no vídeo 1, `POST /api/rename/1` e `POST /api/embed-chapters/1` respondem 409 com a palavra "cortes" na mensagem.
- [ ] Um corte avulso em andamento também conta como ocupado.
- [ ] Sem nada rodando, as rotas se comportam como hoje.

## Referências
Especificação E-01 (`docs/diagnostico-2026-12/09-especificacoes-de-correcao-v1.3.md`). Mesmo PR das issues de F11 e F25. Origem: diagnóstico v1.0, bug 2.
```

### I-03 — Fila ignora atualização em andamento (F11)

**Título:** Fila noturna começa um vídeo enquanto a atualização instala as dependências
**Rótulos:** `bug`, `área: operação`
**Gravidade:** média

```markdown
## Resumo
`queue_manager.tick` não consulta `updater.get_apply_state()`. Se a atualização por git estiver no `pip install` (que leva minutos), o agendador inicia o próximo item da fila.

## Como reproduzir
1. Montar uma fila com um vídeo para daqui a 1 minuto.
2. Aplicar uma atualização que reinstale dependências.
3. O worker sobe com o código novo e as bibliotecas pela metade.

## Efeito
Processamento falha de forma confusa, ou falha só depois de horas, numa noite em que ninguém está olhando.

## Critério de aceite
- [ ] Com a atualização em andamento e item `waiting` na fila, `tick()` devolve `"updating"` e nenhum worker é iniciado.
- [ ] Quando a atualização termina, a fila segue normalmente.

## Referências
Especificação E-01. Mesmo PR das issues de F10 e F25. Origem: diagnóstico v1.0, bug 3.
```

### I-04 — Reiniciar, atualizar ou desligar no meio de cortes ou de atualização (F25)

**Título:** Reiniciar, aplicar atualização e "desligar ao terminar" não esperam cortes nem a atualização
**Rótulos:** `bug`, `área: operação`, `área: cortes`
**Gravidade:** média-alta

```markdown
## Resumo
As únicas travas antes de encerrar o servidor ou o PC olham os workers. Quatro caminhos passam direto:
1. `POST /api/update/restart` durante o `pip install` da atualização: o servidor reinicia com as bibliotecas pela metade.
2. A mesma rota com um lote de cortes rodando: o lote some e o corte em andamento fica pela metade.
3. `POST /api/update/apply` com lote de cortes rodando: na instalação pelo `.exe`, o servidor fecha 2,5 s depois de abrir o instalador.
4. Fim da fila com "desligar ao terminar": `shutdown /s /t 0` com o lote ainda gravando.
Além disso, o lote de cortes e a atualização não impedem o Windows de suspender.

## Como reproduzir
O roteiro `docs/diagnostico-2026-12/prototipos/reproducao-terceira-rodada-v1.3.py` reproduz os quatro caminhos (F25a a F25d) sem alterar o aplicativo. O caminho mais provável no uso real é salvar em "Configurações avançadas", que chama o reinício logo depois de gravar.

## Efeito
No pior caso o programa não abre mais depois da atualização. Nos outros, cortes perdidos sem aviso.

## Critério de aceite
- [ ] Uma função única de "ocupado" junta workers, lote de cortes, corte avulso e atualização, e é usada pelo reinício, pela atualização, pela restauração de backup e pela ação de energia da fila.
- [ ] As quatro situações respondem 409 com uma frase que diz o que está rodando e o que fazer.
- [ ] A ação de energia é adiada (não cancelada) enquanto houver corte.
- [ ] O PC não suspende no meio de um lote de cortes nem de uma atualização.
- [ ] Na tela de configurações, quando o reinício for recusado, aparece "Configurações salvas" e um botão "Reiniciar agora", em vez de erro em vermelho.
- [ ] O roteiro de reprodução passa a imprimir "não reproduzido" em F25a a F25d.

## Referências
Especificação E-01; ajuste de tela U-05 e U-06 (documento 12, seção 3.1). Teste no Windows: W-04, W-05 e W-06 (documento 10). Mesmo PR das issues de F10 e F11.
```

### I-10 — Dois cortes com o mesmo título se sobrescrevem (F17)

**Título:** Dois cortes com o mesmo título, ao mesmo tempo, viram um arquivo só
**Rótulos:** `bug`, `área: cortes`
**Gravidade:** média

```markdown
## Resumo
`_unique_path` (`app/lossless_media.py`) escolhe o nome livre antes de o arquivo existir, e o FFmpeg é chamado com `-y`. Dois cortes simultâneos recebem o mesmo nome e um sobrescreve o outro.

## Como reproduzir
1. Exportar ao mesmo tempo dois cortes do mesmo vídeo com o título "Mesmo título" (1–4 s e 10–18 s), por exemplo lote rodando mais corte avulso, ou duas abas.
2. As duas respostas dizem sucesso, com o mesmo nome de arquivo.
3. Sobra um único arquivo, que não corresponde a nenhum dos dois pedidos.

## Efeito
Corte perdido sem aviso.

## Critério de aceite
- [ ] Os dois cortes geram dois arquivos (`Título.mkv` e `Título (2).mkv`), cada um com o trecho pedido.
- [ ] A reserva do nome é atômica: 50 reservas do mesmo nome em 8 threads devolvem 50 caminhos diferentes.

## Referências
Especificação E-02. Mesmo PR da issue de F18. Origem: documento 07, seção 3.1.
```

### I-11 — Corte que falha deixa arquivo parcial (F18)

**Título:** Corte que falha (por exemplo, disco cheio) deixa um arquivo quebrado com o nome final
**Rótulos:** `bug`, `área: cortes`, `área: ux`
**Gravidade:** média

```markdown
## Resumo
Quando o FFmpeg falha no meio do corte, o arquivo parcial fica na pasta de cortes com o nome final e parece válido no Explorer. A mensagem mostrada é o fim do log do FFmpeg.

## Como reproduzir
1. Apontar a pasta de cortes para um disco quase cheio (no teste, partição de 400 KB).
2. Exportar um corte de 19 s com todas as faixas.
3. Fica um arquivo de 400 KB com o nome do corte; a próxima tentativa ganha " (2)".

## Efeito
O usuário acha que o corte existe e só descobre ao abrir. A mensagem não diz "disco cheio".

## Critério de aceite
- [ ] O corte grava em `<nome>.parcial.mkv` e só renomeia no sucesso; em qualquer falha, o parcial é apagado.
- [ ] Com erro "No space left on device", a mensagem devolvida começa com "Acabou o espaço no disco" (texto que já existe na tabela de erros simples).

## Referências
Especificação E-02. Mesmo PR da issue de F17. Origem: documento 07, seção 3.2.
```

### I-18 — Instalador corrompe pasta com acento no `.env` (F26)

**Título:** Instalador grava errado no `.env` uma pasta de dados com acento ou cedilha
**Rótulos:** `bug`, `área: operação`
**Gravidade:** média

```markdown
## Resumo
`LerEnv` e `GravarEnv` em `installer/Instalar.ps1` usam `Get-Content` sem `-Encoding`. No Windows PowerShell 5.1, que o instalador chama, um arquivo sem BOM é lido como ANSI e regravado como UTF-8. A cada passagem o acento é codificado de novo. `installer/Desinstalar.ps1` lê do mesmo jeito.

## Como reproduzir
1. Instalar escolhendo uma pasta de dados como `C:\Users\João\Vídeos\BanidoStudio\data`.
2. Abrir o `.env` do código: `BANIDO_BASE_DIR` aparece com caracteres estranhos no lugar de "ã" e "í".
(Reproduzido por emulação; confirmação no Windows no teste W-07.)

## Efeito
O programa cria e usa uma pasta com nome estranho; gravações, banco, modelos e cortes vão para lá. O padrão do instalador não tem acento, por isso ainda não apareceu.

## Critério de aceite
- [ ] Todas as chamadas a `Get-Content` dos scripts do instalador usam `-Encoding` (teste que lê o texto dos `.ps1`).
- [ ] Cinco passagens de leitura e gravação mantêm "João" e "Vídeos" iguais à entrada.
- [ ] O `.env` continua em UTF-8 sem BOM.

## Referências
Especificação E-06. Teste no Windows: W-07. Origem: documento 08, seção 3.2.
```

---

## 3. Correções P1

### I-12 — Corte rápido começa sem som (F19)

**Título:** Corte rápido começa sem som nos primeiros segundos e a conferência sai sempre amarela
**Rótulos:** `bug`, `área: cortes`
**Gravidade:** média

```markdown
## Resumo
No corte rápido (sem recodificar), o vídeo só pode começar num quadro-chave, então começa antes do ponto pedido. O áudio passa pelo filtro e começa exatamente no ponto pedido. Resultado: os primeiros segundos ficam sem som, e a conferência acusa diferença de sincronia em todo corte rápido.

## Como reproduzir
Corte de 3 s a 8 s num vídeo com quadro-chave em 0 s: vídeo começa em 0,000 s, áudio em 2,956 s, arquivo com 8 s.

## Efeito
Cortes com silêncio no início e um aviso amarelo que aparece sempre, o que ensina a ignorar avisos.

## Critério de aceite
- [ ] O corte rápido começa no quadro-chave anterior, com imagem e som juntos (diferença menor que 0,1 s).
- [ ] A duração fica limitada (no exemplo de 7 a 12 s com quadro-chave a cada 5 s, entre 7 s e 12,5 s).
- [ ] A conferência fica "ok" e mostra a nota "O corte começa X s antes do ponto escolhido (corte rápido)".
- [ ] O corte exato continua igual.

## Referências
Especificação E-03. Teste no Windows: W-10. Origem: documento 07, seção 3.3.
```

### I-13 — Renomear pareia o MKV com a legenda errada (F20 e Bug 9)

**Título:** Renomear pode deixar o MKV ao lado da legenda de outro vídeo e não leva o arquivo de capítulos
**Rótulos:** `bug`, `área: backend`
**Gravidade:** média

```markdown
## Resumo
`rename_mkv_and_srt` escolhe o nome do MKV e o da legenda separadamente. Se já existe uma legenda com o nome novo, o MKV fica com o nome limpo e a legenda certa ganha " (2)". O arquivo ` - capitulos.txt` não é renomeado. Se o banco falhar depois de renomear, o vídeo aponta para um arquivo que não existe mais.

## Como reproduzir
1. Pasta com `2026-12-10 21-00-00.mkv`, a legenda dele e uma legenda antiga `2026-12-10 21-00-00 - ARK - Noite.srt`.
2. Renomear para "Noite" com jogo "ARK".
3. Na pasta, `... Noite.mkv` fica ao lado de `... Noite.srt`, que é a legenda antiga.

## Efeito
Quem sobe à mão no YouTube, e a própria sincronização com a pasta do OBS, pegam a legenda errada.

## Critério de aceite
- [ ] MKV, legenda e capítulos recebem o mesmo nome-base; se qualquer um já existir, os três ganham o mesmo sufixo.
- [ ] A legenda antiga continua intacta.
- [ ] Se gravar no banco falhar, o MKV volta ao nome antigo e a resposta é um erro claro.

## Referências
Especificação E-04. Teste no Windows: W-13. Origem: documento 07, seção 3.4, e documento 02, bug 9.
```

### I-15 — Lotes não pausam durante o jogo nem a gravação (F22)

**Título:** "Normalizar tudo" e o lote de cortes não pausam quando o jogo ou o OBS estão ativos
**Rótulos:** `bug`, `área: desempenho`
**Gravidade:** média

```markdown
## Resumo
A pausa automática (`game_guard.wait_while_paused`) só é chamada na transcrição. O modo `normalize_batch` do worker e o lote de cortes leem e escrevem no disco das gravações sem pausar.

## Como reproduzir
Com o jogo aberto e o OBS gravando, mandar "Normalizar tudo". A normalização segue vídeo após vídeo. (Confirmação no Windows no teste W-12.)

## Efeito
Nos PCs mais fracos, pode derrubar quadros da gravação em curso. Uma gravação pausada no OBS por mais de 60 s pode entrar no lote ainda aberta.

## Critério de aceite
- [ ] Os dois lotes pausam entre um vídeo e outro com a mesma mensagem e o mesmo botão "Continuar mesmo assim" da transcrição.
- [ ] O vídeo que o OBS está gravando é pulado com aviso.
- [ ] Cancelar o lote durante a pausa encerra sem iniciar o próximo item.

## Referências
Especificação E-09. Origem: documento 07, seção 3.6.
```

### I-19 — Erro inesperado vira "Erro 500" e não fica em log (F27)

**Título:** Erro inesperado no servidor aparece como "Erro 500" ou "SyntaxError" e não vai para nenhum arquivo de log
**Rótulos:** `bug`, `área: ux`, `área: backend`
**Gravidade:** média

```markdown
## Resumo
`app/main.py` não tem tratador global de exceções. O servidor responde "Internal Server Error" em texto puro; o painel mostra "Erro 500" ou "SyntaxError: Unexpected token 'I'". O traceback fica só na janela do console. "Relatar um problema" não inclui os logs de atualização.

## Como reproduzir
Renomear um vídeo que está aberto no player (no Windows, `PermissionError [WinError 32]`). A resposta é HTTP 500 em texto puro e nada é gravado na pasta de logs.

## Efeito
O usuário não sabe o que fazer, e o Matheus não recebe o erro no relatório.

## Critério de aceite
- [ ] Erro inesperado devolve JSON com a mensagem simples da tabela de erros (por exemplo, a de arquivo em uso) e sem a palavra "Traceback".
- [ ] O traceback vai para `logs/servidor.log` (rotativo, 1 MB x 3), sem o corpo da requisição.
- [ ] "Relatar um problema" inclui `servidor.log` e `update_*.log`.
- [ ] `HTTPException` continua chegando com a mensagem original.

## Referências
Especificação E-07. Teste no Windows: W-08. Origem: documento 08, seção 3.3.
```

### I-20 — Restaurar backup ressuscita a fila (F28)

**Título:** Restaurar um backup traz de volta a fila antiga e o "desligar ao terminar"
**Rótulos:** `bug`, `área: operação`
**Gravidade:** média

```markdown
## Resumo
`restore_backup` copia o banco inteiro e preserva só as chaves secretas e a pasta de backup. A tabela `process_queue` e as chaves `queue_*` voltam ao estado do dia do backup. O backup automático semanal é feito na abertura, então pode capturar uma fila montada para a noite.

## Como reproduzir
1. Fila com um vídeo para as 23:00 e "desligar ao terminar".
2. Fazer backup; esvaziar a fila e desligar a ação.
3. Dias depois, restaurar o backup: o primeiro `tick()` inicia o vídeo antigo e o PC desliga ao terminar.

## Efeito
Quem restaura para recuperar as vozes vê o programa reprocessar vídeos já prontos e desligar o PC.

## Critério de aceite
- [ ] Depois da restauração, não há itens `waiting` nem `running` na fila; `done` e `failed` ficam como histórico.
- [ ] As chaves `queue_*` ficam como estavam antes da restauração.
- [ ] Ação de energia com prazo vencido no backup não desliga o PC.
- [ ] O resumo da restauração avisa que a fila foi esvaziada.

## Referências
Especificação E-08. Teste no Windows: W-09. Origem: documento 08, seção 3.4.
```

---

## 4. Correções P2 e P3

### I-01 — Jogo com hífen derruba o worker (F9)

**Título:** Nome de jogo ou contexto que começa com hífen impede o processamento
**Rótulos:** `bug`, `área: backend`, `good first issue`
**Gravidade:** média-baixa

```markdown
## Resumo
`app/worker_control.py` passa `"--game", valor` como dois argumentos. Um valor como `-ARK-` ou `--` é lido pelo `argparse` como outra opção.

## Como reproduzir
`python -m app.worker ... --game -ARK-` termina com `argument --game: expected one argument`, código 2.

## Efeito
O processamento não começa e a saída é registrada como queda, gerando relatório de erro desnecessário.

## Critério de aceite
- [ ] Os argumentos usam a forma `--game=<valor>` (idem `--context`, `--model`, `--engine`).
- [ ] Com jogo `-ARK-` e contexto `--`, o worker recebe exatamente esses textos.

## Referências
Especificação E-10. Protótipo com teste em `docs/diagnostico-2026-12/prototipos/propostas-correcoes-v1.0.patch`. Origem: documento 02, bug 1.
```

### I-05 — Checkpoint ignora a configuração (F12)

**Título:** Repetir a transcrição depois de trocar glossário, idioma ou modelo reaproveita o resultado antigo
**Rótulos:** `bug`, `área: transcrição`
**Gravidade:** baixa-média

```markdown
## Resumo
A assinatura do checkpoint (`app/transcription/pipeline.py`) é só `nome|tamanho|mtime`. Pastas `TEMP_DIR/video_{id}_work` de trabalhos com erro não são apagadas.

## Como reproduzir
1. Transcrever um vídeo e interromper no meio.
2. Trocar o glossário ou o modelo.
3. Repetir: o trecho já transcrito é reaproveitado com a configuração antiga.

## Efeito
O usuário corrige o glossário e o erro continua. Temporários ocupam disco.

## Critério de aceite
- [ ] A assinatura inclui modelo, idioma e um resumo do glossário; mudar qualquer um descarta o checkpoint com uma linha de log.
- [ ] Pastas de trabalho de vídeos sem processamento ativo e com mais de 14 dias são apagadas na abertura; a de um vídeo em processamento nunca.

## Referências
Especificação E-12. Mesmo PR da issue de F29. Origem: documento 02, risco 7.
```

### I-06 — Persistência segura (F13)

**Título:** `settings.json` pode corromper numa queda de energia; conexões do banco sem fechamento garantido
**Rótulos:** `refatoração`, `área: backend`
**Gravidade:** baixa-média

```markdown
## Resumo
`database.save_setting` grava `settings.json` direto, sem arquivo temporário. `get_connection` é usado 28 vezes em `database.py` sem `try/finally`.

## Efeito
Queda de energia no meio da gravação corrompe as configurações. Exceção deixa conexão aberta até o coletor de lixo.

## Critério de aceite
- [ ] PR 1: `settings.json` gravado em arquivo temporário e trocado com `os.replace`; um erro no meio da gravação deixa o arquivo anterior intacto.
- [ ] PR 2: `get_connection` como gerenciador de contexto, usado com `with` em todo `database.py`.

## Referências
Especificação E-13 (dois PRs). Versão de esquema fica para depois do PR 2. Origem: documento 02, risco 10.
```

### I-07 — Endurecimento do painel (F14)

**Título:** Modo rede: cabeçalhos contra clickjacking, sessão por login e logout só por POST
**Rótulos:** `enhancement`, `área: backend`
**Gravidade:** média (só no modo rede)

```markdown
## Resumo
O painel não envia `X-Frame-Options` nem `frame-ancestors`. O cookie de sessão é fixo por processo, `/logout` aceita GET e `_FAILURES` cresce sem limite.

## Critério de aceite
- [ ] `X-Frame-Options: DENY` e `Content-Security-Policy: frame-ancestors 'none'` em todas as respostas.
- [ ] Sessão aleatória por login, com expiração de 7 dias; cookie copiado deixa de valer depois do logout.
- [ ] `GET /logout` devolve 405.
- [ ] `_FAILURES` com no máximo 1.000 entradas.

## Referências
Especificação E-14. A interface atual não tem botão de sair, então a mudança para POST não quebra nada visível. Origem: documento 03, itens 1.1 a 1.4.
```

### I-08 — Atualização por git sem desfazer (F15)

**Título:** Se o `pip` falhar durante a atualização por git, o programa fica no código novo com dependências antigas
**Rótulos:** `bug`, `área: operação`
**Gravidade:** média (só para quem usa a cópia git)

```markdown
## Resumo
`updater._run_apply` faz o merge e depois o `pip install`. Se o `pip` falhar, não há volta ao commit anterior.

## Critério de aceite
- [ ] Com `pip` falhando depois do merge, o `HEAD` volta ao de antes e as dependências antigas são reinstaladas.
- [ ] A tela mostra "A atualização falhou e o Banido Studio voltou para a versão anterior. Nada foi perdido."

## Referências
Especificação E-18. Seguir tags em vez da `main` é a decisão D-9 do backlog. Teste no Windows: W-03.
```

### I-09 — `pillow <13` (F16)

**Título:** Liberar o `pillow` até a versão 13 para receber correções de segurança
**Rótulos:** `enhancement`, `good first issue`
**Gravidade:** média

```markdown
## Resumo
`requirements.txt` (linha 19) e `requirements-dev.txt` limitam `pillow>=10.2.0,<13.0.0`. O `pip-audit` aponta 42 vulnerabilidades conhecidas nas versões permitidas.

## Critério de aceite
- [ ] Faixa alterada para `<14.0.0` em `requirements.txt` **e** em `requirements-dev.txt` (a CI instala só o segundo).
- [ ] Suíte inteira passando com a versão 13 (principalmente `test_thumbnails.py` e `test_mosaic_generator.py`).
- [ ] Saída do `pip-audit -r requirements.txt` anexada ao PR.

## Referências
Especificação E-15.
```

### I-14 — FFmpeg e FFprobe sem tempo limite (F21)

**Título:** Arquivo que não responde (Google Drive, HD externo) trava o corte para sempre
**Rótulos:** `bug`, `área: cortes`, `área: desempenho`
**Gravidade:** média (risco)

```markdown
## Resumo
15 chamadas a FFmpeg e FFprobe usam `subprocess.run` sem `timeout`. As de corte, renomeação e prévia rodam dentro da requisição.

## Efeito
O botão fica em "Exportando..." sem fim, e cada travamento ocupa uma das 40 threads do servidor.

## Critério de aceite
- [ ] Toda inspeção com FFprobe passa por uma função com tempo limite de 60 s.
- [ ] Cortes e mosaicos usam limite proporcional à duração (`max(120, duração * 4)` s).
- [ ] Em tempo esgotado, a mensagem é "O arquivo demorou demais para responder. Se ele está no Google Drive, deixe-o disponível off-line."
- [ ] Um teste falha se aparecer `subprocess.run` com `ffmpeg` ou `ffprobe` sem `timeout=` no pacote `app`.

## Referências
Especificação E-05. Lista das chamadas no documento 07, seção 3.5. Teste no Windows: W-11.
```

### I-16 — Tempo `inf` ou duração `nan` (F23)

**Título:** Capítulos com tempo `inf` ou duração `nan` derrubam a gravação dos capítulos
**Rótulos:** `bug`, `good first issue`
**Gravidade:** baixa

```markdown
## Resumo
`lossless_media._parse_ts_sec` aceita `"inf"`, `"nan"` e `"1e309"`; `_build_chapter_entries` faz `int(round(nan))`.

## Como reproduzir
`_build_chapter_entries([{"time": "inf"}], [], 100, "chapters")` levanta `OverflowError`.

## Critério de aceite
- [ ] Valores não finitos viram `None`; duração não finita é tratada como zero.
- [ ] Estratégia nova no teste de propriedades existente.

## Referências
Especificação E-17. Mesmo PR da issue de F24.
```

### I-17 — Segmento nulo (F24)

**Título:** Segmento `None` derruba a lista de participantes
**Rótulos:** `bug`, `good first issue`
**Gravidade:** baixa

```markdown
## Resumo
`app/ai/youtube.py`, linha 110, chama `seg.get("speaker")` sem conferir se `seg` é dicionário.

## Como reproduzir
`normalize_ai_data({"segments": [None]}, 100)` levanta `AttributeError`.

## Critério de aceite
- [ ] Segmentos que não são dicionário são ignorados e a lista de participantes sai vazia.

## Referências
Especificação E-17. Mesmo PR da issue de F23.
```

### I-21 — Logs sem limite (F29)

**Título:** Pasta de logs cresce sem limite
**Rótulos:** `enhancement`, `área: operação`
**Gravidade:** baixa

```markdown
## Resumo
`job_*.log`, `job_*_boot.log`, relatórios de queda e `update_*.log` nunca são apagados.

## Critério de aceite
- [ ] Na abertura, apagar logs com mais de 90 dias, mantendo sempre os 50 mais novos.
- [ ] Relatórios de queda com menos de 90 dias nunca são apagados.

## Referências
Especificação E-12. Mesmo PR da issue de F12.
```

### I-22 — Prévia de áudio (C6)

**Título:** Prévia de áudio toca o trecho errado quando duas janelas têm o mesmo segundo inteiro
**Rótulos:** `bug`, `área: cortes`, `good first issue`
**Gravidade:** baixa

```markdown
## Resumo
`app/routers/media.py` usa `int(s)` e `int(e)` no nome do arquivo de cache da prévia.

## Como reproduzir
Ouvir a prévia de 10,2–15,7 s e depois a de 10,9–15,1 s: a segunda toca o mesmo áudio da primeira.

## Critério de aceite
- [ ] Chave do cache em milissegundos; as duas janelas do exemplo geram nomes diferentes.

## Referências
Especificação E-11. Protótipo com teste no patch v1.0. Origem: documento 02, bug 5.
```

### I-23 — Editor do `.env` (Bug 8)

**Título:** Configurações de texto perdem `#` e apóstrofo sem aviso
**Rótulos:** `bug`, `área: ux`, `good first issue`
**Gravidade:** baixa

```markdown
## Resumo
`app/env_settings.py`, linha 235, troca `"`, `'` e `#` por espaço. O valor já é gravado entre aspas duplas e o leitor do `.env` não trata `#` como comentário dentro do valor, então só a aspa dupla precisa ser recusada.

## Como reproduzir
Salvar o nome do grupo `Banido's #1`: ele volta como `Banido s  1`.

## Critério de aceite
- [ ] `Banido's #1` é gravado e relido igual.
- [ ] Valor com aspas duplas é recusado com a mensagem "não use aspas duplas", em vez de alterado em silêncio.

## Referências
Especificação E-16. Origem: documento 02, bug 8.
```

### I-24 — Workers órfãos (risco 4)

**Título:** Fechar a janela do servidor deixa o worker e o FFmpeg rodando sozinhos
**Rótulos:** `bug`, `área: operação`
**Gravidade:** média (hipótese a confirmar no Windows)

```markdown
## Resumo
O worker é iniciado como processo separado e `ACTIVE_PROCESSES` vive só na memória. Se o servidor cair ou a janela for fechada, o worker continua; ao reabrir, o painel mostra o vídeo como livre.

## Como reproduzir
Teste W-14: fechar a janela do servidor durante uma transcrição e conferir o Gerenciador de Tarefas.

## Efeito
Segundo worker no mesmo vídeo, falta de memória na placa e colisão de checkpoints.

## Critério de aceite
- [ ] No Windows, workers associados a um Job Object com encerramento automático; fechar o servidor fecha os workers e o FFmpeg deles.
- [ ] Em outros sistemas, nada muda.

## Referências
Especificação E-19. Pré-requisito do item F2 do roteiro (retomada automática). Origem: documento 02, risco 4.
```

---

## 5. Qualidade e features

### I-25 — `pip-audit` e Dependabot (Qualidade 14)

**Título:** Conferir vulnerabilidades das dependências na CI
**Rótulos:** `enhancement`

```markdown
## Resumo
Nenhuma etapa da CI confere vulnerabilidades conhecidas das dependências. O `pillow` (issue do F16) só foi notado rodando `pip-audit` à mão.

## Critério de aceite
- [ ] Etapa `pip-audit -r requirements.txt` na CI, que avisa sem bloquear no início.
- [ ] Dependabot semanal para `pip` e `github-actions`, sem merge automático.

## Referências
Documento 03 (CI) e documento 11.
```

### I-26 — Cache-busting automático (Qualidade 15)

**Título:** Trocar o `?v=N` manual dos arquivos do painel por uma versão automática
**Rótulos:** `refatoração`, `área: ux`

```markdown
## Resumo
Os arquivos JS e CSS são carregados com `?v=N` escrito à mão. Esquecer de aumentar o número faz o navegador dos amigos usar o arquivo antigo depois de uma atualização.

## Critério de aceite
- [ ] O servidor acrescenta a versão do programa (ou o resumo do arquivo) automaticamente às referências de JS e CSS.
- [ ] Depois de uma atualização, a página carrega os arquivos novos sem limpar o cache.

## Referências
Documento 03 (frontend).
```

### I-27 — Modo Simples (E9)

**Título:** Modo Simples: três passos para quem só quer o vídeo pronto
**Rótulos:** `enhancement`, `área: ux`

```markdown
## Resumo
O painel tem muitas abas e opções para usuários leigos. Proposta em três PRs pequenos:
1. Unificar as abas que se sobrepõem.
2. Tela inicial com 3 cartões (sugestão: escolher a gravação, processar, baixar o pacote de publicação).
3. Botão "Modo avançado" com a preferência salva.

## Critério de aceite
- [ ] Um usuário novo chega ao pacote de publicação sem abrir nenhuma aba avançada.
- [ ] Nada do modo atual é removido; o modo avançado mostra tudo como hoje.

## Referências
Documento 06 (E9) e documento 11. Relacionado ao tour (E8), cujos textos aguardam revisão (D-8).
```

### I-28 — Bandeja do sistema e pasta monitorada (E10, E11)

**Título:** Ícone na bandeja do sistema e entrada automática de gravações novas
**Rótulos:** `enhancement`, `área: operação`

```markdown
## Resumo
1. **Bandeja (E10):** ícone para abrir o painel, ver o progresso e sair, sem janela de console. Reduz o risco de alguém fechar o console no meio de um trabalho.
2. **Pasta monitorada (E11):** uma gravação nova e estável na pasta do OBS entra sozinha na fila.

## Critério de aceite
- [ ] Bandeja: sair pela bandeja usa a mesma trava de "ocupado" da issue de F25.
- [ ] Pasta monitorada: só entra arquivo sem modificação há pelo menos 60 s e que o OBS não está gravando.

## Referências
Documento 06 (E10, E11). A pasta monitorada depende da decisão sobre subpastas na #132. Pode virar duas issues.
```

---

## 6. Ordem sugerida para abrir

1. **Primeiro, as P0** (I-02, I-03, I-04, I-10, I-11, I-18): são as que um PR resolveria já.
2. **Depois as P1** (I-12, I-13, I-15, I-19, I-20), junto com o PR de cada uma.
3. **As marcadas `good first issue`** (I-01, I-09, I-16, I-17, I-22, I-23) servem para quem quiser ajudar no projeto, ou como aquecimento.
4. **Features (I-27, I-28)** só quando o Matheus decidir priorizá-las.

## 7. Histórico

| Versão | Data | Autor | Alteração |
|---|---|---|---|
| 1.4 | 2026-12-12 | Matheus Alves de Souza | Primeira versão: 28 textos de issue com reprodução, gravidade, critério de aceite e referência às especificações |
