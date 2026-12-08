# ✈️ South Africa Flight Monitor

Busca automática de preços de passagens **Brasília → África do Sul**, com aviso no Telegram.

| Ida \ Destino | Joanesburgo (JNB) | Cidade do Cabo (CPT) | Durban (DUR) |
|---|:-:|:-:|:-:|
| 10/07/2027 | ✔ | ✔ | ✔ |
| 11/07/2027 | ✔ | ✔ | ✔ |
| 12/07/2027 | ✔ | ✔ | ✔ |

Volta em **25/07/2027**, 2 adultos, econômica, 2 bagagens de mão. Os preços são mostrados **por pessoa**.

## Como funciona

```
 GitHub Actions ──(dias ímpares, 09:17 Brasília)──▶ main.py
                                                     │  9 buscas (1 por destino x data)
                                                     ▼
                                          SerpAPI / Google Flights
                                                     │  preço total ÷ 2 = preço por pessoa
                                                     ▼
      ┌──────────────────────────┬───────────────────┴─────────────┐
      ▼                          ▼                                 ▼
 data/historico.csv      Resumo na aba Actions           Telegram (toda rodada)
 (memória dos preços)    (tabela completa)               🚨 destaque se houver alerta
```

**Quando é alerta 🚨**
1. Preço por pessoa **≤ R$ 3.500** (`preco_alvo_por_pessoa`), ou
2. Preço por pessoa **caiu 5% ou mais** em relação ao menor valor já visto naquela combinação.

## Orçamento de buscas (plano grátis do SerpAPI = 250/mês)

| Frequência | Buscas/mês | Cabe no grátis? |
|---|:-:|:-:|
| 1x por dia | ~270 | ❌ |
| **Dias ímpares (padrão)** | **~144** | ✅ sobra para testes manuais |

## Configuração (uma vez só)

### 1. Chave do SerpAPI
`Settings → Secrets and variables → Actions → New repository secret`
- Nome: `SERPAPI_API_KEY` · Valor: sua chave (serpapi.com → Dashboard)

### 2. Bot do Telegram
1. No Telegram, abra o **@BotFather**, envie `/newbot` e siga as instruções. Copie o **token**.
2. Abra a conversa com o seu bot novo e envie qualquer mensagem (ex.: "oi").
3. No navegador, abra `https://api.telegram.org/bot<SEU_TOKEN>/getUpdates` e procure
   `"chat":{"id": 123456789 ...}`. Esse número é o **chat id**.
4. Crie mais dois secrets: `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`.

### 3. Primeiro teste
`Actions → South Africa Flight Monitor → Run workflow`. Em ~1 minuto chega a mensagem no Telegram.

## Ajustes no `config.json`

| Campo | Para que serve |
|---|---|
| `preco_alvo_por_pessoa` | Valor que dispara alerta imediato |
| `queda_minima_pct` | Queda (%) que dispara alerta |
| `adultos` / `bagagens_mao` | Passageiros e bagagens de mão |
| `telegram_resumo_em_toda_rodada` | `false` = Telegram só quando houver alerta |

## Testar sem gastar buscas

```bash
MOCK_DIR=pasta_com_jsons python main.py
```
Cada arquivo se chama `DESTINO_DATA.json` (ex.: `JNB_2027-07-10.json`) no formato da resposta do SerpAPI.
