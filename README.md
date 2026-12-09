# ✈️ South Africa Flight Monitor

Busca automática de preços **São Paulo (GRU) → África do Sul**, com aviso no Telegram.

Ida em **10, 11 ou 12/07/2027**, volta em **25/07/2027**. São 2 adultos, classe econômica, 2 bagagens de mão.
Os preços são mostrados **por pessoa**.

## Rotas monitoradas (4 rotas x 3 datas = 12 buscas por rodada)

| Rota | Ida | Volta | Tipo |
|---|---|---|---|
| GRU→JNB / JNB→GRU | Joanesburgo | Joanesburgo | ida e volta |
| GRU→CPT / CPT→GRU | Cidade do Cabo | Cidade do Cabo | ida e volta |
| GRU→JNB / CPT→GRU | Joanesburgo | Cidade do Cabo | **rota aberta** |
| GRU→CPT / JNB→GRU | Cidade do Cabo | Joanesburgo | **rota aberta** |

Uma **rota aberta** (em inglês, *open jaw*) é quando você chega por uma cidade e volta por outra.
Exemplo: chegar a Joanesburgo, ir de carro ou de voo doméstico até Cidade do Cabo e voltar de lá.
No Google Flights, esse tipo de busca é feito no modo *multi-city*.

## Como funciona

```
 GitHub Actions ──(dias ímpares, 09:17 Brasília)──▶ main.py
                                                     │  12 buscas (rota x data)
                                                     ▼
                                          SerpAPI / Google Flights
                                                     │  preço total ÷ 2 = por pessoa
                                                     ▼
      ┌──────────────────────────┬───────────────────┴─────────────┐
      ▼                          ▼                                 ▼
 data/historico.csv      Resumo na aba Actions           Telegram (toda rodada)
 (memória dos preços)    (tabela completa)
```

## Os 3 sinais

| Sinal | Quando aparece | Para que serve |
|---|---|---|
| 🚨 **Alerta** | Preço por pessoa ≤ R$ 3.500, ou queda de 5% ou mais vs. o menor preço já visto na rota | "Compre agora" |
| 🏆 **Melhor da semana** | Preço de hoje é o menor da rota nos últimos 7 dias | Tendência de queda |
| 🥇 **Campeã dos 7 dias** | A oferta mais barata entre todas as rotas nos últimos 7 dias (🆕 se foi achada hoje) | Referência para decidir |

## Orçamento de buscas (plano grátis do SerpAPI = 250/mês)

| Configuração | Buscas/rodada | Rodadas/mês | Buscas/mês | Cabe? |
|---|:-:|:-:|:-:|:-:|
| **Só GRU, dias ímpares (atual)** | 12 | ~16 | **~192** | ✅ |
| BSB + GRU, dias ímpares | 24 | ~16 | ~384 | ❌ |
| BSB + GRU, a cada 4 dias | 24 | ~8 | ~192 | ✅ |

## Configuração (uma vez só)

Os segredos ficam em `Settings → Secrets and variables → Actions`:
- `SERPAPI_API_KEY`: chave do SerpAPI
- `TELEGRAM_TOKEN` e `TELEGRAM_CHAT_ID`: bot do Telegram

Para criar o bot: abra o **@BotFather** no Telegram, envie `/newbot` e copie o token. Mande um "oi" para o bot.
Depois abra `https://api.telegram.org/bot<SEU_TOKEN>/getUpdates` e copie o número em `"chat":{"id": ...}`.

## Ajustes no `config.json`

| Campo | Para que serve |
|---|---|
| `origens` | Aeroportos de saída (ex.: `["GRU"]` ou `["BSB", "GRU"]`) |
| `destinos` | Aeroportos na África do Sul |
| `rotas_abertas` | `true` = inclui as rotas abertas |
| `preco_alvo_por_pessoa` | Valor que dispara 🚨 na hora |
| `queda_minima_pct` | Queda (%) que dispara 🚨 |
| `janela_melhor_oferta_dias` | Janela dos selos 🏆 e 🥇 |
| `buscar_vendedor` / `vendedor_somente_agendado` | Liga a busca de vendedor / só nas rodadas agendadas |
| `parcelamento_referencia` | Sua tabela de parcelamento por site |
| `telegram_resumo_em_toda_rodada` | `false` = Telegram só quando houver 🚨 ou 🏆 |

O histórico da primeira fase (saindo de BSB, incluindo Durban) está guardado em `data/historico_bsb_2026-12.csv`.

## A mensagem no Telegram

1. **Cabeçalho**: data da consulta, passageiros.
2. **🥇 Melhor oferta dos últimos 7 dias**: cartão completo com voos da ida (horários, companhia, nº do voo, conexões, duração).
3. **🚨 Alertas** de preço.
4. **🥈 🥉 2ª e 3ª melhores** da rodada, também detalhadas.
5. **📋 Todas as opções** em uma linha cada (🔁 ida e volta · 🔀 rota aberta).

Obs.: o Google Flights detalha só os voos da **ida** na primeira etapa da busca. Os horários da volta exigiriam 1 busca extra por opção, então ficam no link.

## 🛒 Vendedor e 💳 parcelamento da melhor oferta

Nas rodadas **agendadas**, o monitor faz **+2 buscas** só para a oferta mais barata da rodada:
1. escolhe o voo de volta mais barato (e mostra os horários da volta);
2. pergunta ao Google Flights **quem vende** (ex.: LATAM, Decolar, 123milhas) e por quanto.

O SerpAPI **não informa parcelamento**. Por isso existe uma tabela de referência que **você preenche** no `config.json`:

```json
"parcelamento_referencia": {
  "LATAM": "até 10x s/juros",
  "Decolar": "até 12x s/juros"
}
```

O nome é procurado dentro do nome do vendedor (maiúsculas não importam). Na mensagem aparece como
`💳 Decolar: até 12x s/juros¹`, com a nota *¹ referência da sua tabela, confirme no site*.
Vendedor fora da tabela aparece como *parcelamento: confira no site*.

Para ver isso numa execução manual, marque **"Buscar quem vende a melhor oferta"** no Run workflow (gasta 2 buscas).

| Configuração | Buscas/mês |
|---|:-:|
| 12 buscas + 2 do vendedor, dias ímpares | ~224 de 250 |

## Reenviar a última consulta (0 buscas)

`Actions → South Africa Flight Monitor → Run workflow`, marque **"Apenas reenviar o último resultado"** e clique em **Run workflow**.
O monitor lê a última rodada salva em `data/historico.csv` e manda de novo ao Telegram, com os sinais 🚨 🏆 🥇. Não consulta o SerpAPI.

## Testar sem gastar buscas

```bash
MOCK_DIR=pasta_com_jsons python main.py
```
Cada arquivo se chama `ORIGEM_IDA-VOLTA_DATA.json` (ex.: `GRU_JNB-CPT_2027-07-10.json`).
O conteúdo segue o formato da resposta do SerpAPI.
