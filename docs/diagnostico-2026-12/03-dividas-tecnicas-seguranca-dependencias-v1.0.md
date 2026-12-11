---
titulo: Dívidas técnicas, segurança e dependências
versao: 1.0
data: 2026-12-11
autor: Matheus Alves de Souza
emails:
  - matheusalvessouza1@gmail.com
  - alvesmatheus@prefeitura.sp.gov.br
---

# Dívidas técnicas, segurança e dependências — v1.0

## 1. Segurança do painel

| # | Item | Local | Risco | Recomendação |
|---|---|---|---|---|
| 1.1 | **Sem proteção contra clickjacking** (`X-Frame-Options`/`frame-ancestors`) | `app/main.py` | Médio: uma página maliciosa aberta no mesmo PC pode embutir o painel e induzir cliques em "restaurar backup" ou "desligar" | Middleware de cabeçalhos (protótipo incluído) |
| 1.2 | **Cookie de sessão com valor fixo por processo** (HMAC de mensagem constante) | `app/security.py:35` | Médio em modo rede: cookie copiado vale até reiniciar; `logout` não invalida | Sessão aleatória por login, guardada em memória com expiração |
| 1.3 | `logout` aceita **GET** | `app/main.py:132` | Baixo: logout forçado por link | Aceitar só POST com token |
| 1.4 | `_FAILURES` sem limite de tamanho | `app/security.py:28` | Baixo: crescimento de memória com muitos IPs | Limpeza periódica ou `OrderedDict` com teto |
| 1.5 | `/vozes_amigos`, `/cortes` e `/mosaics` servidos **sem token** no modo local | `app/main.py:147-149` | Baixo: qualquer processo local lê vozes e cortes | Aceitável no modo local; no modo rede já há senha |
| 1.6 | **Chaves de API em texto puro** no SQLite e no `settings.json` | `app/database.py` | Médio: backup ou cópia da pasta expõe as chaves | DPAPI (Windows) ou `keyring` |
| 1.7 | `ALLOWED_HOSTS = "*"` quando escuta em `0.0.0.0` | `app/config.py` | Baixo (mitigado pela senha) | Lista com IPs da máquina |

## 2. Atualizador e cadeia de suprimentos

1. **Integridade sem autenticidade:** o SHA-256 vem da **mesma release** do instalador; quem consegue trocar o `.exe` troca o `.sha256`. A verificação ainda é **opcional** — a v1.0 não tinha `.sha256` e o código aceita só o tamanho.
   - **Recomendação:** assinatura com **minisign** (chave pública embutida no app) e, a médio prazo, **assinatura de código** do instalador (SignPath gratuito para código aberto ou Azure Trusted Signing).
2. **Instalação via git acompanha a `main` diretamente:** qualquer commit na `main` chega aos usuários.
   - **Recomendação:** canal **estável por tags** (padrão) e canal "testes" opcional.
3. **Sem desfazer:** se o `pip install` falhar após o merge, o código fica novo e as dependências antigas. O `old_sha` já é conhecido.
   - **Recomendação:** `git reset --hard <old_sha>` automático em caso de falha, com mensagem clara.
4. **Instalador baixa e executa `get-pip.py` e `7zr.exe` sem conferir hash**; FFmpeg vem da versão "latest" da BtbN.
   - **Recomendação:** fixar versões e hashes no script.
5. **Sem arquivo de travamento** (lockfile) de dependências; faixas largas (`torch<2.8`).

## 3. Dependências

| Pacote | Situação | Recomendação |
|---|---|---|
| **pillow** | `12.3.0` instalado; **42 vulnerabilidades conhecidas**, corrigidas no `13.0.0`; faixa `<13.0.0` impede a correção | Faixa `<14.0.0` (protótipo incluído; suíte passa) |
| **torch** | índice `cu121`, cujo máximo é **2.5.1**; vulnerabilidade conhecida em `torch.load` (CVE-2025-32434) corrigida em 2.6; provável falta de suporte à arquitetura das RTX série 50 (hipótese a confirmar) | Migrar para índice **`cu128`** com torch ≥ 2.7, testando faster-whisper/ctranslate2 |
| **ctranslate2 + faster-whisper + torch** | Combinação instável relacionada à queda `0xC0000409` (#127) | Fixar o trio em versões testadas juntas (#127) |
| **SpeechBrain** | Roda no mesmo processo do Whisper | Processo separado (#127) reduz quedas por conflito de CUDA |

**Observação:** `pip-audit` foi executado apenas com as dependências leves; torch e ctranslate2 não foram auditados neste ambiente.

## 4. CI e release

1. **CI atual:** `ruff`, `mypy` (permissivo, vários arquivos ignorados), `node --check`, `pytest` com piso de cobertura 55%.
2. **Lacunas:**
   1. **Sem runner Windows**, apesar de o produto ser Windows-first (caminhos, `CREATE_NO_WINDOW`, nomes reservados).
   2. **`release.yml` não roda testes** antes de gerar o instalador.
   3. **Actions sem SHA fixo** e permissão `contents: write` no nível do workflow inteiro.
   4. **Sem Dependabot, `pip-audit` ou CodeQL.**
   5. Hash da release gerado manualmente (v1.0 ficou sem).
3. **Recomendações:** job `windows-latest`, `needs: test` na release, actions fixadas por SHA, `permissions` por job, `pip-audit` no CI e geração automática do `.sha256` (e assinatura).

## 5. Cobertura de testes

1. **Total:** 62%.
2. **Módulos críticos com baixa cobertura:** `transcription/pipeline.py` **9%**, `worker.py` **10%**, `transcription/runtime.py` 18%, `routers/ai.py` 23%, `routers/processing.py` 31%, `voice_bank.py` 41%, `worker_control.py` 42%, `lossless_media.py` 44%.
3. **Recomendação:** testes de integração com **MKV sintético** gerado por FFmpeg no CI (6 faixas de áudio com tons distintos, 60 s) e modelo Whisper `tiny` em CPU, cobrindo extração, cortes, capítulos e normalização.

## 6. Frontend

1. **Cache manual `?v=N`:** fácil esquecer de incrementar; sugerir hash do arquivo calculado no servidor ao montar o `index.html`.
2. **Scripts clássicos com variáveis globais** e ordem garantida por teste; migração gradual para ES modules quando houver nova tela.
3. **7 abas com sobreposição** (ex.: "Pacote de publicação" × "Descrição do YouTube"); ver Modo Simples no doc. 04.
4. **Pontos positivos:** teste que audita `innerHTML`, modernização M1–M7 concluída.

## 7. Documentação e organização

1. **CHANGELOG sem a entrada da v1.1.**
2. Issues e roteiro (#62) com itens já concluídos; revisar e fechar.
3. Ramos antigos (`feat/rust-migration`, `docs/modern-web-m3…`, `docs/modern-web-m4…`) podem ser arquivados.
