---
titulo: "Rascunho do guia de instalação para os amigos"
versao: "1.4"
data: "2026-12-12"
autor: "Matheus Alves de Souza"
emails:
  - "matheusalvessouza1@gmail.com"
  - "alvesmatheus@prefeitura.sp.gov.br"
repositorio: "MatheusAlves350/banido-studio-ai"
base: "main @ 8470dcc (release v1.1)"
status: "proposta; o docs/INSTALACAO_AMIGOS.md real não foi alterado"
relacionados:
  - "12-revisao-ux-documentacao-e-mensagens-v1.3.md (U-13, U-14)"
  - "11-backlog-unico-priorizado-v1.3.md (item 52)"
  - "17-rascunho-readme-v1.4.md"
---

# Rascunho do guia de instalação para os amigos (v1.4)

## 1. O que é este documento

1. É o **texto completo proposto** para substituir `docs/INSTALACAO_AMIGOS.md`, aplicando as correções **U-13** e os acréscimos **U-14** do documento 12.
2. **Nada foi trocado no repositório.** A troca é um PR só de texto, prioridade **P1** no backlog (item 52), porque este é o primeiro documento que os amigos leem.
3. Os links do rascunho valem a partir de `docs/`, onde o arquivo real mora.
4. Os nomes de botões e telas foram conferidos no código da v1.1 (mesma tabela da seção 4 do documento 17).

## 2. O que muda em relação ao guia atual

| Trecho atual | Problema | No rascunho |
|---|---|---|
| "edite o arquivo `%LOCALAPPDATA%\BanidoStudio\codigo\.env`" para escolher pastas | Manda o leigo editar arquivo, o que contraria a regra de "nada de configuração manual" | Tela **Configuração inicial** na primeira abertura e **Configurações → Configurações avançadas** depois |
| "Atualizar: baixe o instalador novo e execute-o de novo" | O painel já atualiza pelo botão **Versão** | Botão **Versão → Atualizar agora**; reinstalar por cima continua como plano B |
| "o atualizador por git clone (PR #2) não funciona nesta instalação" | Desatualizado: a instalação pelo `.exe` tem atualizador próprio por release | Removido |
| "As chaves de IA podem ser colocadas pela tela de Configurações" | Não diz que a do Gemini é **grátis** nem que é opcional | Chave opcional e grátis; a tela mostra onde pegar; sem chave, IA pelo navegador |
| Tabela de problemas só cobre a instalação | Faltam os problemas de depois de instalar | Nova tabela "Depois de instalar" |
| Nada sobre pedir ajuda | O botão "Relatar um problema" existe e ninguém sabe | Seção **"Como pedir ajuda"** com o que vai no arquivo |
| Nada sobre o OBS | Gravação com faixas erradas estraga a identificação de vozes | Passo **Conferir o OBS** |
| Nada sobre desinstalar | `docs/DESINSTALAR.md` existe sem link | Link no fim |
| "Duas cópias ao mesmo tempo: use portas diferentes (`BANIDO_PORT` no `.env`)" | A porta não está na tela de Configurações avançadas; seria edição manual | "Peça ajuda ao Matheus"; a parte técnica fica na seção de quem mantém |

## 3. Pendências antes de publicar

1. **Canal de ajuda:** trocar "pelo canal que o grupo já usa" pelo canal exato, se houver um fixo.
2. **D-12:** nome definitivo do fluxo de copiar e colar no navegador.
3. **Frase sobre atualizar com cortes em andamento:** é temporária, enquanto o achado **F25** (especificação E-01) não for corrigido.

---

**Início do rascunho** (copiar daqui até "Fim do rascunho")

---

# Instalação simples no Windows (para quem não programa)

Este guia instala o Banido Studio AI **sem** precisar instalar Python, FFmpeg, MKVToolNix ou CUDA à mão, e sem editar nenhum arquivo.

## O que você precisa

1. Windows 10 ou 11 de 64 bits.
2. Placa de vídeo **NVIDIA** com o driver atualizado (recomendado: 8 GB de memória de vídeo). Sem NVIDIA o programa funciona, mas a transcrição fica bem mais lenta.
3. Cerca de **15 GB livres** no disco para o programa e os modelos. As gravações ocupam espaço à parte.
4. Internet durante a instalação (os downloads são grandes).

## Instalar

### Opção A: instalador (recomendada)

1. Abra a página **Releases** do repositório no GitHub e baixe `BanidoStudio-Setup.exe`.
2. Dê dois cliques. Se aparecer o aviso azul **"O Windows protegeu o computador"**, clique em **Mais informações** e depois em **Executar assim mesmo**. O aviso aparece porque o instalador ainda não tem assinatura digital paga; é esperado.
3. Escolha onde instalar o programa e onde guardar os dados e as gravações. Prefira um disco com bastante espaço e **evite pastas sincronizadas** (Google Drive, OneDrive).
4. Aguarde. Uma janela preta mostra o andamento; pode levar de 10 a 30 minutos.
5. Ao terminar, use o atalho **Banido Studio AI** na Área de Trabalho. O painel abre no navegador.

### Opção B: sem instalador (ZIP do GitHub)

1. No GitHub, clique em **Code > Download ZIP** e extraia a pasta.
2. Dê dois cliques em `Instalar_Banido_Studio.bat`.
3. O instalador mostra uma **lista de discos com o espaço livre** e indica o recomendado. Digite o número e aperte Enter (só Enter escolhe o recomendado), ou digite **P** para escolher uma pasta numa janela.
4. Use o atalho criado na Área de Trabalho.

Se já existe uma instalação, ela aparece como "já instalado aqui (será atualizado)" e é a opção padrão. Para ter uma cópia separada, de teste, escolha outra pasta ou outro disco: ela ganha um atalho com nome próprio.

## Primeiro uso

1. **Configuração inicial.** Na primeira abertura aparece uma tela com quatro perguntas: a pasta onde o OBS salva as gravações (botão **Escolher pasta...**), seu nome, o nome do canal e a chave do Google Gemini. Clique em **Salvar e continuar**. Se preferir, **Pular por enquanto**; a tela volta pelo botão **Abrir assistente de configuração**, em Configurações.
2. **Chave do Gemini.** É **opcional e gratuita**; a própria tela mostra onde pegá-la. Com ela, o programa gera títulos, capítulos e descrição sozinho. Sem ela, você usa a **IA pelo navegador (copiar e colar)**: o programa copia o pedido pronto e você cola a resposta de volta.
3. **Conferir o OBS.** No menu lateral, clique em **Conferir o OBS**. A tela mostra se o microfone e o Discord estão gravando em faixas separadas e sugere os ajustes. Nada muda até você confirmar, e dá para desfazer.
4. **Seu computador está pronto?** O quadro com esse nome, na tela inicial, mostra o que está certo e o que falta (placa de vídeo, FFmpeg, espaço em disco).
5. **Primeira transcrição.** Na primeira vez, o modelo de transcrição (cerca de **3 GB**) é baixado. Isso acontece uma vez só.

Para mudar pastas, seu nome, o modelo de transcrição e outras opções depois: **Configurações → Configurações avançadas**. Não é preciso editar nenhum arquivo.

## Atualizar

1. O botão **Versão**, no rodapé do menu lateral, mostra um aviso quando há versão nova. Para conferir na hora, clique nele e depois em **Verificar agora**.
2. Clique em **Atualizar agora**. O programa baixa a versão nova, confere o arquivo e reinicia. Suas configurações, gravações, cortes, vozes e o banco ficam guardados.
3. **Atualize quando nada estiver sendo processado ou cortado.**

Plano B: baixar o instalador novo e executá-lo por cima também atualiza, mantendo os dados.

## Problemas comuns

### Na instalação

| O que aconteceu | O que fazer |
|---|---|
| A instalação parou no meio | Execute o instalador de novo: ele continua de onde parou. |
| No final aparece "CUDA disponível: nao" | Atualize o driver da NVIDIA e execute o instalador de novo. |
| Erro de rede ou de download | Confira a internet e o antivírus e execute de novo. O registro fica em `%LOCALAPPDATA%\BanidoStudio\instalacao.log`. |

### Depois de instalar

| O que aconteceu | O que fazer |
|---|---|
| O painel não abre ou aparece "Outro programa está usando a porta" | Feche a janela preta do Banido Studio que ficou aberta e abra de novo pelo atalho. Se continuar, reinicie o computador. |
| A transcrição está muito lenta | Olhe o quadro **"Seu computador está pronto?"**: sem placa NVIDIA ou com driver antigo, o programa usa o processador, que é bem mais lento. Atualize o driver da NVIDIA. |
| O processamento pausou sozinho | É de propósito: o programa pausa quando o OBS está gravando ou um jogo em tela cheia está aberto, para não atrapalhar. Ele continua sozinho quando você para; se quiser seguir agora, clique em **Continuar mesmo assim**. Dá para desligar em **Configurações avançadas → Pausar enquanto o OBS grava**. |
| As vozes saem trocadas ou todas como a mesma pessoa | Clique em **Conferir o OBS** e veja se o microfone e o Discord estão em faixas separadas. Gravações antigas, feitas antes do ajuste, continuam misturadas. |
| Aviso de pouco espaço em disco | Libere espaço no disco das gravações. Nos vídeos com volume já ajustado, o botão **Remover cópia do áudio original** libera espaço; use só depois de conferir que o volume ficou bom. |
| Quero usar duas cópias ao mesmo tempo | Cada cópia precisa de uma porta diferente. Peça ajuda ao Matheus. |

## Como pedir ajuda

1. Leia a mensagem na tela: ela diz **o que aconteceu** e **o que fazer agora**.
2. Se não resolver, clique em **Relatar um problema**. O botão fica no menu lateral, no aviso de erro e no histórico de processamentos.
3. Clique em **Gerar relatório de problema (.zip)** e mande o arquivo para o Matheus pelo canal que o grupo já usa. Quem tem conta no GitHub também pode usar **Abrir issue no GitHub**.

**O que vai no arquivo:** os registros das últimas 24 horas (sem as falas transcritas), o resultado da verificação do programa, as versões instaladas, o histórico das últimas execuções e o relatório de queda, se houver.

**O que não vai:** vídeos, chaves de IA, falas, endereços IP e caminhos de pastas pessoais. Se a verificação encontrar algo assim, o programa bloqueia o download do arquivo.

## Desinstalar

Veja [DESINSTALAR.md](DESINSTALAR.md). Por padrão, seus dados (gravações, cortes, vozes e banco) ficam guardados.

## Para quem mantém o projeto

1. `installer/Instalar.ps1`: faz a instalação (Python embutido 3.11, PyTorch CUDA 12.1, FFmpeg, MKVToolNix).
2. `installer/banido_studio.iss`: script do Inno Setup que empacota o código no `.exe`.
3. `.github/workflows/release.yml`: ao criar uma tag `v*`, o GitHub Actions compila o instalador e anexa à release, com o arquivo `.sha256`.
4. **Atualização:** a instalação pelo `.exe` usa o atualizador por release (`app/release_updater.py`), que baixa o instalador novo, confere tamanho e SHA-256 e executa sem perguntas, preservando o `.env` e os dados. A instalação por `git clone` usa `app/updater.py`.
5. **Duas cópias ao mesmo tempo:** cada uma precisa de `BANIDO_PORT` diferente no seu `.env`. Esse campo não está na tela de Configurações avançadas.

---

**Fim do rascunho**

---

## 4. Notas para quem for aplicar

1. **"Aviso de pouco espaço em disco":** o botão **Remover cópia do áudio original** fica na tela de cada vídeo e só aparece quando o volume já foi ajustado e o vídeo não está em processamento (`app/static/index.html` e `app/static/js/videos.js`).
2. **"Ele continua sozinho quando você para":** é o comportamento de `game_guard.wait_while_paused`, que volta a trabalhar quando o motivo da pausa some. O achado **F22** (lote de normalização sem pausa de jogo) mostra uma exceção; enquanto não for corrigido, o lote de volume não pausa.
3. **Linha das vozes trocadas:** a explicação é deliberadamente simples. A identificação depende da Faixa 2 (microfone) e da Faixa 3 (Discord); detalhes técnicos ficam no README.
4. **Item 3 de "Para quem mantém":** o `.sha256` na release existe desde a v1.1 (achado F7 parcial no documento 14). Conferir o `release.yml` no momento da troca.
