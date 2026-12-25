# Instalação simples no Windows (para quem não programa)

Este guia explica como instalar o Banido Studio AI **sem** instalar Python, FFmpeg, MKVToolNix ou CUDA manualmente.

## O que você precisa

1. Windows 10 ou 11 de 64 bits.
2. Placa de vídeo **NVIDIA** com o driver atualizado (recomendado: 8 GB de VRAM). Sem placa NVIDIA o programa roda, porém a transcrição fica muito mais lenta.
3. Cerca de **25 GB livres** se programa e dados ficarem no mesmo disco (**10 GB** para o programa + **15 GB** para dados e modelos; gravações ocupam espaço à parte). Se separar em dois discos, basta ter 10 GB no do programa e 15 GB no dos dados.
4. Conexão com a internet durante a instalação (downloads grandes).

## Opção A: instalador (.exe)

1. Abra a página **Releases** do repositório no GitHub e baixe `BanidoStudio-Setup.exe`.
2. *(Opcional, recomendado)* Se quiser confirmar que o instalador foi compilado oficialmente pelo GitHub Actions deste repositório antes de executá-lo, rode no PowerShell com o [GitHub CLI](https://cli.github.com/) instalado:
   ```powershell
   gh attestation verify BanidoStudio-Setup.exe --repo MatheusAlves350/banido-studio-ai
   ```
3. Dê dois cliques. O Windows pode exibir o aviso azul "O Windows protegeu o computador" porque o instalador ainda não é assinado digitalmente: clique em **Mais informações** e depois em **Executar assim mesmo**.
4. Avance o assistente e aguarde. Uma janela preta mostrará o andamento (pode levar de 10 a 30 minutos).
5. Ao terminar, use o atalho **Banido Studio AI** na Área de Trabalho. O painel abre no navegador.

## Opção B: sem instalador (ZIP do GitHub)

1. No GitHub, clique em **Code > Download ZIP** e extraia a pasta.
2. Dê dois cliques em `Instalar_Banido_Studio.bat`.
3. O instalador mostra uma **lista de discos com o espaço livre** e indica o recomendado. Digite o número e aperte Enter (só Enter = opção recomendada), ou digite **P** para escolher uma pasta numa janela. Não é preciso digitar caminhos.
4. Use o atalho criado na Área de Trabalho.

Se já existe uma instalação em uma das opções, ela aparece marcada como "já instalado aqui (será atualizado)" e é a opção padrão. Nada é alterado no restante do Windows.

Para instalar uma cópia separada (por exemplo, de teste), escolha **outra pasta ou outro disco** na lista. A cópia ganha um atalho com nome próprio (`Banido Studio AI (<pasta>)`) na Área de Trabalho.

## Primeiro uso

- Na primeira transcrição o modelo Whisper (cerca de 3 GB) é baixado automaticamente.
- Para escolher onde ficam as gravações, cortes, pastas e ajustes do Whisper, use o **editor visual de `.env`** direto no painel (**Configurações → Configurações avançadas**). Se preferir editar manualmente, o arquivo fica em `<pasta-de-instalacao>\codigo\.env` (por padrão `%LOCALAPPDATA%\BanidoStudio\codigo\.env`). Recomenda-se um SSD com bastante espaço, não uma pasta sincronizada (Google Drive, OneDrive).
- As chaves de IA (Gemini, NVIDIA) também são configuradas pela tela de **Configurações** do painel.

## Atualizar

- **Instalação via `.exe` (1 clique):** abra o painel e clique em **Versão** (canto inferior esquerdo do menu lateral). O programa consulta a última release no GitHub, baixa `BanidoStudio-Setup.exe`, confere tamanho e **SHA-256** antes de executar e atualiza preservando `.env` e dados.
- **Reinstalação manual ou ZIP:** você também pode baixar e executar o instalador novo por cima (ou rodar `Instalar_Banido_Studio.bat` de uma versão mais nova). A pasta de dados (gravações, banco, cortes, vozes) é preservada.

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| A instalação parou no meio | Execute o instalador de novo: ele continua de onde parou. |
| "CUDA disponível: nao" no final | Atualize o driver da NVIDIA e reinstale com o instalador. |
| Erro de rede/download | Verifique a internet/antivírus e execute de novo. O registro fica em `<pasta-de-instalacao>\instalacao.log` (por padrão `%LOCALAPPDATA%\BanidoStudio\instalacao.log`). |
| Duas cópias ao mesmo tempo | Use portas diferentes (`BANIDO_PORT` no `.env`). |

## Para quem mantém o projeto

- `installer/Instalar.ps1`: faz toda a instalação (Python embutido 3.11, PyTorch CUDA 12.1 ou CPU, FFmpeg BtbN, MKVToolNix).
- `installer/banido_studio.iss`: script do Inno Setup que empacota o código no `.exe`.
- `.github/workflows/release.yml`: ao criar uma tag `v*` (ex.: `v1.1`), o GitHub Actions compila o instalador, gera `BanidoStudio-Setup.exe.sha256`, publica o atestado de proveniência de build do GitHub e anexa os arquivos à release.
- Atualizador integrado: instalações feitas via `.exe` usam `app/release_updater.py` (GitHub Releases com verificação de tamanho e SHA-256); instalações feitas via `git clone` usam `app/updater.py` (`git merge --ff-only`).
