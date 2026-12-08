"""
South Africa Flight Monitor: Brasília (BSB) -> Joanesburgo, Cidade do Cabo e Durban

Fluxo de cada execução:
  1. Lê config.json (rotas, datas, passageiros, preço-alvo)
  2. Faz 1 busca no SerpAPI (Google Flights) para cada destino x data de ida (9 buscas)
  3. Calcula o menor preço POR PESSOA (preço total / nº de adultos)
  4. Salva em data/historico.csv e compara com o histórico
  5. Manda o resumo pelo Telegram, com destaque para os alertas
     (preço <= preço-alvo ou queda >= X% vs. menor preço já visto)

Só usa a biblioteca padrão do Python: nada para instalar.
"""

import csv
import html
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
HISTORICO = BASE / "data" / "historico.csv"
SERPAPI_URL = "https://serpapi.com/search.json"
FUSO = ZoneInfo("America/Sao_Paulo")

COLUNAS = [
    "consultado_em", "destino", "cidade", "ida", "volta", "adultos",
    "preco_total", "preco_por_pessoa", "companhias", "escalas",
    "duracao_min", "nivel_preco", "link",
]


def brl(v):
    return f"R$ {v:,.0f}".replace(",", ".")


# ---------------------------------------------------------------- consulta
def buscar_voos(cfg, destino, ida):
    """Faz UMA busca no SerpAPI (consome 1 crédito do plano)."""
    mock = os.getenv("MOCK_DIR")  # modo teste: lê JSON local, não gasta crédito
    if mock:
        arq = Path(mock) / f"{destino}_{ida}.json"
        return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {"error": "sem mock"}

    params = {
        "engine": "google_flights",
        "type": 1,  # 1 = ida e volta
        "departure_id": cfg["origem"],
        "arrival_id": destino,
        "outbound_date": ida,
        "return_date": cfg["data_volta"],
        "adults": cfg["adultos"],
        "bags": cfg.get("bagagens_mao", 0),
        "travel_class": cfg.get("classe", 1),
        "currency": cfg.get("moeda", "BRL"),
        "hl": "pt-BR",
        "gl": "br",
        "api_key": os.environ["SERPAPI_API_KEY"],
    }
    url = f"{SERPAPI_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "SouthAfricaFlightMonitor/2.0"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.loads(resp.read().decode("utf-8"))


def melhor_opcao(resposta, adultos):
    """Extrai o itinerário mais barato. O Google Flights devolve o preço TOTAL
    de todos os passageiros; dividimos pelo nº de adultos para ter o valor por pessoa."""
    opcoes = resposta.get("best_flights", []) + resposta.get("other_flights", [])
    opcoes = [o for o in opcoes if isinstance(o.get("price"), (int, float))]
    if not opcoes:
        return None
    o = min(opcoes, key=lambda x: x["price"])
    trechos = o.get("flights", [])
    return {
        "preco_total": o["price"],
        "preco_por_pessoa": round(o["price"] / adultos, 2),
        "companhias": " / ".join(dict.fromkeys(t.get("airline", "?") for t in trechos)),
        "escalas": len(o.get("layovers", [])),
        "duracao_min": o.get("total_duration", ""),
        "nivel_preco": resposta.get("price_insights", {}).get("price_level", ""),
        "link": resposta.get("search_metadata", {}).get("google_flights_url", ""),
    }


# ---------------------------------------------------------------- histórico
def ler_historico():
    if not HISTORICO.exists():
        return []
    with HISTORICO.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def gravar_historico(linhas):
    HISTORICO.parent.mkdir(parents=True, exist_ok=True)
    novo = not HISTORICO.exists()
    with HISTORICO.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS)
        if novo:
            w.writeheader()
        w.writerows(linhas)


def menor_anterior(historico, destino, ida):
    precos = [float(h["preco_por_pessoa"]) for h in historico
              if h["destino"] == destino and h["ida"] == ida and h["preco_por_pessoa"]]
    return min(precos) if precos else None


# ---------------------------------------------------------------- alertas
def motivo_alerta(cfg, preco, anterior):
    alvo = cfg.get("preco_alvo_por_pessoa")
    if alvo and preco <= alvo:
        return f"abaixo do preço-alvo ({brl(alvo)}/pessoa)"
    if anterior is None:
        return None  # primeira leitura não é alerta, vira referência
    queda = (anterior - preco) / anterior * 100
    if queda >= cfg.get("queda_minima_pct", 5):
        return f"caiu {queda:.1f}% (antes {brl(anterior)}/pessoa)"
    return None


def resumo_markdown(agora, linhas, falhas, adultos):
    md = [f"## ✈️ BSB → África do Sul ({agora})", "",
          f"Preços **por pessoa**, ida e volta ({adultos} adultos no total).", "",
          "| Destino | Ida | Por pessoa | Total | Cias | Escalas | Nível Google | Link |",
          "|---|---|---:|---:|---|:-:|---|---|"]
    for l in sorted(linhas, key=lambda x: x["preco_por_pessoa"]):
        link = f"[abrir]({l['link']})" if l["link"] else ""
        md.append(f"| {l['cidade']} ({l['destino']}) | {l['ida']} | "
                  f"**{brl(l['preco_por_pessoa'])}** | {brl(l['preco_total'])} | "
                  f"{l['companhias']} | {l['escalas']} | {l['nivel_preco']} | {link} |")
    if falhas:
        md += ["", "### ⚠️ Falhas", *[f"- {f}" for f in falhas]]
    return "\n".join(md)


def mensagem_telegram(agora, linhas, alertas, falhas):
    e = html.escape
    msg = [f"✈️ <b>BSB → África do Sul</b> ({e(agora)})", "<i>valores por pessoa, ida e volta</i>", ""]
    if alertas:
        msg.append("🚨 <b>OPORTUNIDADE</b>")
        for l, m in alertas:
            msg.append(f"• <a href=\"{e(l['link'])}\">{e(l['cidade'])} ida {l['ida'][8:]}/07</a>: "
                       f"<b>{brl(l['preco_por_pessoa'])}</b> — {e(m)}")
        msg.append("")
    msg.append("📋 <b>Todas as combinações</b>")
    for l in sorted(linhas, key=lambda x: x["preco_por_pessoa"]):
        msg.append(f"• {e(l['destino'])} {l['ida'][8:]}/07: {brl(l['preco_por_pessoa'])}"
                   f" ({e(l['companhias'])}, {l['escalas']} esc.)")
    if falhas:
        msg += ["", f"⚠️ {len(falhas)} consulta(s) com falha: veja a aba Actions."]
    return "\n".join(msg)


def enviar_telegram(texto):
    token, chat = os.getenv("TELEGRAM_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not (token and chat):
        print("(Telegram não configurado: defina TELEGRAM_TOKEN e TELEGRAM_CHAT_ID)")
        return
    data = urllib.parse.urlencode({"chat_id": chat, "text": texto, "parse_mode": "HTML",
                                   "disable_web_page_preview": "true"}).encode()
    try:
        urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage",
                               data=data, timeout=30)
        print("Telegram enviado.")
    except Exception as erro:  # não derruba a execução: o histórico ainda é salvo
        print("ERRO ao enviar Telegram:", erro)


# ---------------------------------------------------------------- principal
def main():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    if not os.getenv("MOCK_DIR") and not os.getenv("SERPAPI_API_KEY"):
        sys.exit("ERRO: defina o secret SERPAPI_API_KEY no GitHub.")

    adultos = cfg["adultos"]
    agora = datetime.now(FUSO).strftime("%d/%m/%Y %H:%M")
    historico = ler_historico()
    novas, alertas, falhas = [], [], []

    for destino, cidade in cfg["destinos"].items():
        for ida in cfg["datas_ida"]:
            rotulo = f"BSB→{destino} {ida}"
            try:
                resp = buscar_voos(cfg, destino, ida)
            except Exception as erro:  # rede, timeout, HTTP 4xx/5xx
                falhas.append(f"{rotulo}: {erro}")
                continue
            if "error" in resp:
                falhas.append(f"{rotulo}: {resp['error']}")
                continue
            op = melhor_opcao(resp, adultos)
            if not op:
                falhas.append(f"{rotulo}: nenhum voo com preço")
                continue

            linha = {"consultado_em": agora, "destino": destino, "cidade": cidade,
                     "ida": ida, "volta": cfg["data_volta"], "adultos": adultos, **op}
            novas.append(linha)
            print(f"{rotulo}: {brl(op['preco_por_pessoa'])}/pessoa "
                  f"(total {brl(op['preco_total'])}, {op['companhias']})")

            motivo = motivo_alerta(cfg, op["preco_por_pessoa"],
                                   menor_anterior(historico, destino, ida))
            if motivo:
                alertas.append((linha, motivo))

    if novas:
        gravar_historico(novas)

    resumo = resumo_markdown(agora, novas, falhas, adultos)
    print("\n" + resumo)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(resumo + "\n")

    if novas and (alertas or cfg.get("telegram_resumo_em_toda_rodada", True)):
        enviar_telegram(mensagem_telegram(agora, novas, alertas, falhas))

    # nenhuma busca deu certo = execução vermelha (o GitHub manda e-mail de falha)
    if not novas:
        sys.exit(1)


if __name__ == "__main__":
    main()
