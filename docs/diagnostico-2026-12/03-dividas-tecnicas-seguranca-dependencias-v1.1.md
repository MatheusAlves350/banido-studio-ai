---
titulo: Dívidas técnicas, segurança e dependências
versao: 1.1
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
---

# Dívidas técnicas, segurança e dependências — v1.1

**Mudança da v1.1:** cada item recebeu a referência ao roadmap (A-F), às issues ou ao plano de qualidade. A assinatura de atualizações e de código foi marcada como **adiada pelo usuário** (item E1, decisão de 26/11/2026).

## 1. Segurança do painel

| # | Item | Local | Risco | Recomendação |
|---|---|---|---|---|
| 1.1 | **Sem proteção contra clickjacking** (`X-Frame-Options`/`frame-ancestors`) | `app/main.py` | Médio: uma página maliciosa aberta no mesmo PC pode embutir o painel e induzir cliques em "restaurar backup" ou "desligar" | Middleware de cabeçalhos (protótipo incluído) — **F14** (novo) |
| 1.2 | **Cookie de sessão com valor fixo por processo** (HMAC de mensagem constante) | `app/security.py:35` | Médio em modo rede: cookie copiado vale até reiniciar; `logout` não invalida | Sessão aleatória por login, guardada em memória com expiração — **F14** |
| 1.3 | `logout` aceita **GET** | `app/main.py:132` | Baixo: logout forçado por link | Aceitar só POST com token — **F14** |
| 1.4 | `_FAILURES` sem limite de tamanho | `app/security.py:28` | Baixo: crescimento de memória com muitos IPs | Limpeza periódica ou `OrderedDict` com teto — **F14** |
| 1.5 | `/vozes_amigos`, `/cortes` e `/mosaics` servidos **sem token** no modo local | `app/main.py:147-149` | Baixo: qualquer processo local lê vozes e cortes | Aceitável no modo local; no modo rede já há senha |
| 1.6 | **Chaves de API em texto puro** no SQLite e no `settings.json` | `app/database.py` | Médio: backup ou cópia da pasta expõe as chaves | DPAPI (Windows) ou `keyring` — **duplicata do F6** |
| 1.7 | `ALLOWED_HOSTS = "*"` quando escuta em `0.0.0.0` | `app/config.py` | Baixo (mitigado pela senha) | Lista com IPs da máquina |

## 2. Atualizador e cadeia de suprimentos

1. **Integridade sem autenticidade:** o SHA-256 vem da **mesma release** do instalador; quem consegue trocar o `.exe` troca o `.sha256`. A verificação ainda é **opcional** — a v1.0 não tinha `.sha256` e o código aceita só o tamanho.
   - **Situação:** o PR **#133** já confere tamanho e SHA-256 quando o `.sha256` existe, e a release v1.1 já o publica.
   - **Recomendação mantida (F7, resto):** tornar o `.sha256` **obrigatório** daqui para frente.
   - **Adiado pelo usuário (E1):** assinatura com minisign ou certificado de código fica só como referência, sem proposta ativa.
2. **Instalação via git acompanha a `main` diretamente:** qualquer commit na `main` chega aos usuários.
   - **Recomendação (F15, novo):** canal **estável por tags** (padrão) e canal "testes" opcional.
3. **Sem desfazer:** se o `pip install` falhar após o merge, o código fica novo e as dependências antigas. O `old_sha` já é conhecido.
   - **Recomendação (F15, novo):** `git reset --hard <old_sha>` automático em caso de falha, com mensagem clara.
4. **Instalador baixa e executa `get-pip.py` e `7zr.exe` sem conferir hash.** A issue **#24** (fechada) passou a conferir Python, FFmpeg (pelo `checksums.sha256` da BtbN) e MKVToolNix; o FFmpeg continua vindo da versão "latest".
   - **Recomendação (complemento da #24):** fixar hash de `get-pip.py` e `7zr.exe` e uma versão datada do FFmpeg.
5. **Sem arquivo de travamento** (lockfile) de dependências; faixas largas (`torch<2.8`).

## 3. Dependências

| Pacote | Situação | Recomendação |
|---|---|---|
| **pillow** | `12.3.0` instalado; **42 vulnerabilidades conhecidas**, corrigidas no `13.0.0`; faixa `<13.0.0` impede a correção | Faixa `<14.0.0` (protótipo incluído; suíte passa) — **F16** (novo) |
| **torch** | índice `cu121`, cujo máximo é **2.5.1**; vulnerabilidade conhecida em `torch.load` (CVE-2025-32434) corrigida em 2.6; provável falta de suporte à arquitetura das RTX série 50 (hipótese a confirmar) | Tratar dentro da **#127**; avaliar `cu128` só depois de conferir as placas dos amigos (PCs mais fracos) |
| **ctranslate2 + faster-whisper + torch** | Combinação instável relacionada à queda `0xC0000409` (#127) | **Duplicata da #127** |
| **SpeechBrain** | Roda no mesmo processo do Whisper | **Duplicata da #127** |

**Observação:** `pip-audit` foi executado apenas com as dependências leves; torch e ctranslate2 não foram auditados neste ambiente.

## 4. CI e release

1. **CI atual:** `ruff`, `mypy` (permissivo, vários arquivos ignorados), `node --check`, `pytest` com piso de cobertura 55%.
2. **Lacunas:**
   1. **Sem runner Windows**, apesar de o produto ser Windows-first (caminhos, `CREATE_NO_WINDOW`, nomes reservados).
   2. **`release.yml` não roda testes** antes de gerar o instalador.
   3. **Actions sem SHA fixo** e permissão `contents: write` no nível do workflow inteiro.
   4. **Sem Dependabot, `pip-audit` ou CodeQL.**
   5. Hash da release gerado manualmente (v1.0 ficou sem).
3. **Recomendações:** job `windows-latest` (complemento do **F5**); `needs: test` na release, actions fixadas por SHA, `permissions` por job e `.sha256` automático (**F7**, resto); `pip-audit` e Dependabot (**Qualidade 14**, novo). A assinatura fica fora (E1 adiado).

## 5. Cobertura de testes

1. **Total:** 62%.
2. **Módulos críticos com baixa cobertura:** `transcription/pipeline.py` **9%**, `worker.py` **10%**, `transcription/runtime.py` 18%, `routers/ai.py` 23%, `routers/processing.py` 31%, `voice_bank.py` 41%, `worker_control.py` 42%, `lossless_media.py` 44%.
3. **Recomendação (duplicata do F5 e do item 4 do plano de qualidade):** testes de integração com **MKV sintético** gerado por FFmpeg no CI (6 faixas de áudio com tons distintos, 60 s) e modelo Whisper `tiny` em CPU, cobrindo extração, cortes, capítulos e normalização.

## 6. Frontend

1. **Cache manual `?v=N`:** fácil esquecer de incrementar; sugerir hash do arquivo calculado no servidor ao montar o `index.html` (**Qualidade 15**, novo).
2. **Scripts clássicos com variáveis globais** e ordem garantida por teste; migração gradual para ES modules quando houver nova tela.
3. **7 abas com sobreposição** (ex.: "Pacote de publicação" × "Descrição do YouTube"); ver **E9** (Modo Simples) no doc. 04.
4. **Pontos positivos:** teste que audita `innerHTML`, modernização M1–M7 concluída.

## 7. Documentação e organização

1. **CHANGELOG do repositório sem a entrada da v1.1.** O texto já existe em `entregas/changelog-v1.1.md` no projeto; basta levá-lo ao `CHANGELOG.md`.
2. A issue **#14** continua aberta no GitHub, embora o changelog da v1.1 dê o assunto por encerrado (#135, #141); a **#62** fecha depois do D6.
3. Ramos antigos (`feat/rust-migration`, `docs/modern-web-m3…`, `docs/modern-web-m4…`) podem ser arquivados.
