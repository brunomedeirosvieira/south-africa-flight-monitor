"""
South Africa Flight Monitor: São Paulo (GRU) -> Joanesburgo / Cidade do Cabo

Fluxo de cada execução:
  1. Lê config.json (origens, destinos, datas, passageiros, preço-alvo)
  2. Monta as rotas. Com "rotas_abertas", a volta pode sair de outra cidade:
       GRU→JNB / JNB→GRU   (ida e volta normal)
       GRU→CPT / CPT→GRU   (ida e volta normal)
       GRU→JNB / CPT→GRU   (rota aberta, "open jaw")
       GRU→CPT / JNB→GRU   (rota aberta)
  3. Faz 1 busca no SerpAPI (Google Flights) por rota x data de ida
  4. Calcula o menor preço POR PESSOA (preço total / nº de adultos)
  5. Salva em data/historico.csv e compara com o histórico:
       🚨 alerta  = preço <= alvo, ou queda >= X% vs. menor preço já visto
       🏆 selo    = menor preço da rota nos últimos N dias
       🥇 destaque = oferta mais barata de todas as rotas nos últimos N dias
  6. Manda o resumo pelo Telegram e escreve a tabela na aba Actions

Só usa a biblioteca padrão do Python: nada para instalar.
"""

import csv
import html
import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from itertools import product
from pathlib import Path
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parent
CONFIG = BASE / "config.json"
HISTORICO = BASE / "data" / "historico.csv"
SERPAPI_URL = "https://serpapi.com/search.json"
FUSO = ZoneInfo("America/Sao_Paulo")
FMT_DATA = "%Y-%m-%d %H:%M"

COLUNAS = [
    "consultado_em", "rota", "origem", "destino_ida", "volta_de", "ida", "volta",
    "adultos", "preco_total", "preco_por_pessoa", "companhias", "escalas",
    "duracao_min", "nivel_preco", "link", "itinerario_ida",
    "itinerario_volta", "vendedores",
]

CIDADES = {
    "GRU": "São Paulo", "JNB": "Joanesburgo", "CPT": "Cidade do Cabo",
    "BSB": "Brasília", "LAD": "Luanda", "ADD": "Adis Abeba", "DXB": "Dubai",
    "DOH": "Doha", "LIS": "Lisboa", "IST": "Istambul", "GIG": "Rio de Janeiro",
}
DIAS_SEMANA = ["seg", "ter", "qua", "qui", "sex", "sáb", "dom"]


def brl(v):
    return f"R$ {v:,.0f}".replace(",", ".")


def dia_mes(data_iso):
    return f"{data_iso[8:10]}/{data_iso[5:7]}"


# ---------------------------------------------------------------- rotas
def montar_rotas(cfg):
    """Lista de (origem, destino_ida, volta_de). Ex.: ("GRU", "JNB", "CPT")."""
    destinos = list(cfg["destinos"])
    rotas = []
    for origem in cfg["origens"]:
        for ida_para, volta_de in product(destinos, destinos):
            if ida_para != volta_de and not cfg.get("rotas_abertas", False):
                continue
            rotas.append((origem, ida_para, volta_de))
    return rotas


def nome_rota(origem, ida_para, volta_de):
    return f"{origem}→{ida_para} / {volta_de}→{origem}"


# ---------------------------------------------------------------- consulta
def buscar_voos(cfg, origem, ida_para, volta_de, ida, token=None):
    """Faz UMA busca no SerpAPI (consome 1 crédito do plano).
    token = ("departure_token", "...") busca os voos de VOLTA da opção escolhida;
    token = ("booking_token", "...") busca QUEM VENDE (sites e preços)."""
    mock = os.getenv("MOCK_DIR")  # modo teste: lê JSON local, não gasta crédito
    if mock:
        sufixo = {None: "", "departure_token": "_volta", "booking_token": "_vendedores"}[
            token[0] if token else None]
        arq = Path(mock) / f"{origem}_{ida_para}-{volta_de}_{ida}{sufixo}.json"
        return json.loads(arq.read_text(encoding="utf-8")) if arq.exists() else {"error": "sem mock"}

    params = {
        "engine": "google_flights",
        "adults": cfg["adultos"],
        "bags": cfg.get("bagagens_mao", 0),
        "travel_class": cfg.get("classe", 1),
        "currency": cfg.get("moeda", "BRL"),
        "hl": "pt-BR",
        "gl": "br",
        "api_key": os.environ["SERPAPI_API_KEY"],
    }
    if ida_para == volta_de:
        # ida e volta normal
        params.update({"type": 1, "departure_id": origem, "arrival_id": ida_para,
                       "outbound_date": ida, "return_date": cfg["data_volta"]})
    else:
        # rota aberta = "multi-city" no Google Flights (2 trechos)
        trechos = [
            {"departure_id": origem, "arrival_id": ida_para, "date": ida},
            {"departure_id": volta_de, "arrival_id": origem, "date": cfg["data_volta"]},
        ]
        params.update({"type": 3, "multi_city_json": json.dumps(trechos)})
    if token:
        params[token[0]] = token[1]

    url = f"{SERPAPI_URL}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers={"User-Agent": "SouthAfricaFlightMonitor/3.0"})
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
        "itinerario_ida": json.dumps(extrair_itinerario(o), ensure_ascii=False),
        "_departure_token": o.get("departure_token"),
    }


def buscar_vendedores(cfg, l):
    """+2 buscas: (1) escolhe a volta mais barata da oferta; (2) pergunta quem vende."""
    args = (cfg, l["origem"], l["destino_ida"], l["volta_de"], l["ida"])
    if not l.get("_departure_token"):
        return
    volta = buscar_voos(*args, token=("departure_token", l["_departure_token"]))
    opcoes = [o for o in volta.get("best_flights", []) + volta.get("other_flights", [])
              if o.get("booking_token") and isinstance(o.get("price"), (int, float))]
    if not opcoes:
        print("Vendedor: nenhuma opção de volta com booking_token")
        return
    v = min(opcoes, key=lambda x: x["price"])
    l["itinerario_volta"] = json.dumps(extrair_itinerario(v), ensure_ascii=False)

    compra = buscar_voos(*args, token=("booking_token", v["booking_token"]))
    sites = []
    for b in compra.get("booking_options", []):
        info = b.get("together") or {}
        if info.get("book_with") and isinstance(info.get("price"), (int, float)):
            sites.append({"site": info["book_with"],
                          "preco_por_pessoa": round(info["price"] / cfg["adultos"], 2)})
    sites.sort(key=lambda x: x["preco_por_pessoa"])
    l["vendedores"] = json.dumps(sites[:3], ensure_ascii=False)
    print("Vendedores:", ", ".join(f"{x['site']} {brl(x['preco_por_pessoa'])}" for x in sites[:3]))


def parcelamento(cfg, site):
    """Procura o site na tabela de referência do config.json (preenchida por você)."""
    for nome, condicao in cfg.get("parcelamento_referencia", {}).items():
        if nome.lower() in site.lower() and condicao:
            return condicao
    return None


def extrair_itinerario(opcao):
    """Guarda só o que a mensagem precisa: trechos (voo, horários) e conexões.
    Obs.: na 1ª etapa da busca o Google Flights detalha apenas o trecho de IDA."""
    trechos = [{
        "de": t.get("departure_airport", {}).get("id", "?"),
        "para": t.get("arrival_airport", {}).get("id", "?"),
        "saida": t.get("departure_airport", {}).get("time", ""),
        "chegada": t.get("arrival_airport", {}).get("time", ""),
        "cia": t.get("airline", ""),
        "voo": t.get("flight_number", ""),
        "duracao": t.get("duration", 0),
    } for t in opcao.get("flights", [])]
    conexoes = [{"id": c.get("id", "?"), "nome": c.get("name", ""),
                 "duracao": c.get("duration", 0)} for c in opcao.get("layovers", [])]
    return {"trechos": trechos, "conexoes": conexoes, "duracao": opcao.get("total_duration", 0)}


# ---------------------------------------------------------------- histórico
def ler_historico():
    if not HISTORICO.exists():
        return []
    with HISTORICO.open(encoding="utf-8") as f:
        linhas = list(csv.DictReader(f))
    for h in linhas:
        h["preco_por_pessoa"] = float(h["preco_por_pessoa"])
        h["quando"] = datetime.strptime(h["consultado_em"], FMT_DATA).replace(tzinfo=FUSO)
    return linhas


def gravar_historico(linhas):
    HISTORICO.parent.mkdir(parents=True, exist_ok=True)
    if HISTORICO.exists():  # migra arquivos antigos que ainda não têm as colunas novas
        with HISTORICO.open(encoding="utf-8") as f:
            leitor = csv.DictReader(f)
            antigas, cabecalho = list(leitor), leitor.fieldnames
        if cabecalho != COLUNAS:
            with HISTORICO.open("w", newline="", encoding="utf-8") as f:
                w = csv.DictWriter(f, fieldnames=COLUNAS, extrasaction="ignore")
                w.writeheader()
                w.writerows(antigas)
    novo = not HISTORICO.exists()
    with HISTORICO.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLUNAS, extrasaction="ignore")
        if novo:
            w.writeheader()
        w.writerows(linhas)


def precos_anteriores(historico, rota, ida, desde=None):
    return [h["preco_por_pessoa"] for h in historico
            if h["rota"] == rota and h["ida"] == ida and (desde is None or h["quando"] >= desde)]


# ---------------------------------------------------------------- sinais
def motivo_alerta(cfg, preco, anteriores):
    """🚨 Alerta: preço-alvo atingido ou queda forte vs. menor preço já visto."""
    alvo = cfg.get("preco_alvo_por_pessoa")
    if alvo and preco <= alvo:
        return f"abaixo do preço-alvo ({brl(alvo)}/pessoa)"
    if not anteriores:
        return None  # primeira leitura não é alerta, vira referência
    menor = min(anteriores)
    queda = (menor - preco) / menor * 100
    if queda >= cfg.get("queda_minima_pct", 5):
        return f"caiu {queda:.1f}% (antes {brl(menor)}/pessoa)"
    return None


def melhor_da_janela(preco, anteriores_janela):
    """🏆 Selo: o preço de hoje é o menor da rota nos últimos N dias."""
    return bool(anteriores_janela) and preco < min(anteriores_janela)


def campea_da_janela(historico, novas, desde):
    """🥇 A oferta mais barata de TODAS as rotas nos últimos N dias (incluindo hoje)."""
    candidatas = [h for h in historico if h["quando"] >= desde] + novas
    return min(candidatas, key=lambda x: x["preco_por_pessoa"]) if candidatas else None


# ---------------------------------------------------------------- saídas
def selos(l):
    return ("🚨 " if l.get("alerta") else "") + ("🏆 " if l.get("top_janela") else "")


def resumo_markdown(agora, linhas, falhas, cfg, campea, dias):
    md = [f"## ✈️ São Paulo → África do Sul ({agora})", "",
          f"Preços **por pessoa** ({cfg['adultos']} adultos). "
          f"🚨 = alerta · 🏆 = menor preço da rota nos últimos {dias} dias", ""]
    if campea:
        md += [f"**🥇 Melhor oferta dos últimos {dias} dias:** {campea['rota']}, ida "
               f"{dia_mes(campea['ida'])}: **{brl(campea['preco_por_pessoa'])}**/pessoa "
               f"(vista em {campea['consultado_em'][:10]})", ""]
    md += ["| | Rota | Ida | Por pessoa | Total | Cias | Escalas | Link |",
           "|---|---|---|---:|---:|---|:-:|---|"]
    for l in sorted(linhas, key=lambda x: x["preco_por_pessoa"]):
        link = f"[abrir]({l['link']})" if l["link"] else ""
        md.append(f"| {selos(l)} | {l['rota']} | {dia_mes(l['ida'])} | "
                  f"**{brl(l['preco_por_pessoa'])}** | {brl(l['preco_total'])} | "
                  f"{l['companhias']} | {l['escalas']} | {link} |")
    if falhas:
        md += ["", "### ⚠️ Falhas", *[f"- {f}" for f in falhas]]
    return "\n".join(md)


def hhmm(data_hora):
    return data_hora[11:16] if len(data_hora) >= 16 else "--:--"


def duracao(minutos):
    try:
        m = int(float(minutos))
    except (TypeError, ValueError):
        return "?"
    return f"{m // 60}h{m % 60:02d}"


def data_extenso(data_iso):
    d = datetime.strptime(data_iso[:10], "%Y-%m-%d")
    return f"{DIAS_SEMANA[d.weekday()]} {d:%d/%m}"


def cidade(codigo):
    return f"{CIDADES.get(codigo, codigo)} ({codigo})"


def ler_json(texto, padrao):
    try:
        return json.loads(texto) if texto else padrao
    except json.JSONDecodeError:
        return padrao


def ler_itinerario(l, coluna="itinerario_ida"):
    return ler_json(l.get(coluna), {})


def linhas_trechos(it):
    e = html.escape
    trechos, conexoes = it.get("trechos", []), it.get("conexoes", [])
    linhas = []
    for i, t in enumerate(trechos):
        dia_extra = ""
        if t["chegada"][:10] and t["saida"][:10] and t["chegada"][:10] != t["saida"][:10]:
            dia_extra = " <i>(+1 dia)</i>"
        linhas.append(f"   🕐 {hhmm(t['saida'])} {e(cidade(t['de']))}")
        linhas.append(f"   ✈️ {e(t['cia'])} {e(t['voo'])} · ⏱️ {duracao(t['duracao'])}")
        linhas.append(f"   🕐 {hhmm(t['chegada'])} {e(cidade(t['para']))}{dia_extra}")
        if i < len(conexoes):
            c = conexoes[i]
            linhas.append(f"   🔄 <i>conexão em {e(cidade(c['id']))} · {duracao(c['duracao'])}</i>")
    paradas = "voo direto" if not conexoes else f"{len(conexoes)} conexão(ões)"
    linhas.append(f"   ⏳ Total: <b>{duracao(it.get('duracao'))}</b> · {paradas}")
    return linhas


def bloco_oferta(l, cabecalho, cfg=None):
    """Cartão completo de uma oferta: rota, preço, vendedores, voos com horários."""
    e = html.escape
    cfg = cfg or {}
    it = ler_itinerario(l)
    it_volta = ler_itinerario(l, "itinerario_volta")
    origem, destino, volta_de = l["origem"], l["destino_ida"], l["volta_de"]
    tipo = "🔀 rota aberta" if destino != volta_de else "🔁 ida e volta"
    linhas = [
        cabecalho,
        f"🗺️ <b>{e(origem)} → {e(destino)}</b> · volta <b>{e(volta_de)} → {e(origem)}</b> ({tipo})",
        f"💵 <b>{brl(float(l['preco_por_pessoa']))}</b> por pessoa "
        f"<i>(total {brl(float(l['preco_total']))})</i>",
    ]
    vendedores = ler_json(l.get("vendedores"), [])
    if vendedores:
        linhas.append("🛒 Vendido por: " + " · ".join(
            f"{e(v['site'])} ({brl(v['preco_por_pessoa'])})" for v in vendedores))
        refs = [(v["site"], parcelamento(cfg, v["site"])) for v in vendedores]
        refs = [(site, c) for site, c in refs if c]
        if refs:
            for site, c in refs:
                linhas.append(f"💳 {e(site)}: <b>{e(c)}</b>¹")
            linhas.append("<i>¹ referência da sua tabela, confirme no site</i>")
        else:
            linhas.append("💳 <i>parcelamento: confira no site</i>")
    linhas += ["", f"🛫 <b>IDA · {data_extenso(l['ida'])}</b>"]
    if it.get("trechos"):
        linhas += linhas_trechos(it)
    else:
        paradas = "voo direto" if str(l["escalas"]) == "0" else f"{l['escalas']} conexão(ões)"
        linhas.append(f"   ✈️ {e(l['companhias'])} · {paradas}")
        linhas.append("   <i>horários detalhados a partir da próxima consulta</i>")
    linhas += ["", f"🛬 <b>VOLTA · {data_extenso(l['volta'])}</b>"]
    if it_volta.get("trechos"):
        linhas += linhas_trechos(it_volta)
    else:
        linhas += [f"   {e(cidade(volta_de))} → {e(cidade(origem))}",
                   "   <i>horários da volta: abra o link</i>"]
    linhas.append(f"🔗 <a href=\"{e(l['link'])}\">Ver no Google Flights</a>")
    return linhas


def mensagem_telegram(agora, linhas, falhas, campea, dias, campea_e_de_hoje, reenvio=False,
                      detalhar=2, cfg=None):
    e = html.escape
    ordenadas = sorted(linhas, key=lambda x: float(x["preco_por_pessoa"]))
    adultos = ordenadas[0]["adultos"] if ordenadas else "?"
    sep = "━━━━━━━━━━━━━━━━━━"
    msg = []
    if reenvio:
        msg.append("🔁 <i>Reenvio da última consulta</i>")
    msg += [
        "🇿🇦 <b>MONITOR DE PASSAGENS</b> ✈️",
        "<b>São Paulo → África do Sul</b>",
        f"📅 Consulta: {e(agora)}",
        f"👥 {adultos} adultos · 💰 valores por pessoa, ida e volta",
        sep,
    ]

    # 🥇 destaque principal
    if campea:
        quando = "nesta consulta" if reenvio else "HOJE"
        selo = f" 🆕 <b>nova, encontrada {quando}!</b>" if campea_e_de_hoje else \
            f" <i>(vista em {e(campea['consultado_em'][:10])})</i>"
        msg += bloco_oferta(campea, f"🥇 <b>MELHOR OFERTA DOS ÚLTIMOS {dias} DIAS</b>{selo}", cfg)
        msg.append(sep)

    # 🚨 alertas
    alertas = [l for l in ordenadas if l.get("alerta")]
    if alertas:
        msg.append("🚨 <b>ALERTAS DE PREÇO</b>")
        for l in alertas:
            msg.append(f"• <a href=\"{e(l['link'])}\">{e(l['rota'])} · {data_extenso(l['ida'])}</a>: "
                       f"<b>{brl(float(l['preco_por_pessoa']))}</b>\n   └ {e(l['alerta'])}")
        msg.append(sep)

    # 🥈🥉 próximas melhores da rodada (detalhadas)
    outras = [l for l in ordenadas if l is not campea][:detalhar]
    medalhas = ["🥈 <b>2ª MELHOR DA RODADA</b>", "🥉 <b>3ª MELHOR DA RODADA</b>"]
    if campea is not None and not campea_e_de_hoje and ordenadas:
        outras = ordenadas[:detalhar]
        medalhas = ["🏅 <b>MELHOR DESTA RODADA</b>", "🥈 <b>2ª MELHOR DESTA RODADA</b>"]
    for l, titulo in zip(outras, medalhas):
        msg += bloco_oferta(l, titulo, cfg)
        msg.append(sep)

    # 📋 todas as opções, compactas
    msg.append("📋 <b>TODAS AS OPÇÕES</b> (ida → volta · preço/pessoa)")
    for l in ordenadas:
        icone = "🔀" if l["destino_ida"] != l["volta_de"] else "🔁"
        it = ler_itinerario(l)
        horario = ""
        if it.get("trechos"):
            horario = f" · 🕐 {hhmm(it['trechos'][0]['saida'])}"
        paradas = "direto" if str(l["escalas"]) == "0" else f"{l['escalas']} conex."
        msg.append(f"{selos(l)}{icone} {e(l['destino_ida'])}→{e(l['volta_de'])} · {dia_mes(l['ida'])}"
                   f"{horario} · <b>{brl(float(l['preco_por_pessoa']))}</b> · {paradas}")
    msg += [
        "",
        f"<i>🔁 ida e volta · 🔀 rota aberta · 🏆 menor preço da rota em {dias} dias · 🚨 alerta</i>",
    ]
    if falhas:
        msg.append(f"⚠️ {len(falhas)} consulta(s) com falha: veja a aba Actions.")
    texto = "\n".join(msg)
    # limite do Telegram: 4.096 caracteres. Primeiro tira os cartões 🥈🥉;
    # se ainda passar, corta linhas inteiras do fim (nunca no meio de uma tag HTML)
    if len(texto) > 4000 and detalhar > 0:
        return mensagem_telegram(agora, linhas, falhas, campea, dias, campea_e_de_hoje,
                                 reenvio, detalhar=0, cfg=cfg)
    while len(texto) > 4000:
        msg = msg[:-2] + ["…"]
        texto = "\n".join(msg)
    return texto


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


# ---------------------------------------------------------------- reenvio
def reenviar_ultima(cfg):
    """Reenvia ao Telegram a última rodada salva no histórico. Não consulta o SerpAPI (0 buscas)."""
    historico = ler_historico()
    if not historico:
        sys.exit("ERRO: o histórico está vazio. Rode uma consulta normal primeiro.")
    dias = cfg.get("janela_melhor_oferta_dias", 7)
    ultima_data = max(h["quando"] for h in historico)
    ultimas = [h for h in historico if h["quando"] == ultima_data]
    anteriores = [h for h in historico if h["quando"] < ultima_data]
    desde = ultima_data - timedelta(days=dias)

    # recalcula os sinais como se fosse o momento daquela rodada
    for l in ultimas:
        preco = l["preco_por_pessoa"]
        l["preco_total"] = float(l["preco_total"])
        l["alerta"] = motivo_alerta(cfg, preco, precos_anteriores(anteriores, l["rota"], l["ida"]))
        l["top_janela"] = melhor_da_janela(
            preco, precos_anteriores(anteriores, l["rota"], l["ida"], desde))

    campea = campea_da_janela(anteriores, ultimas, desde)
    campea_e_da_rodada = campea is not None and any(campea is l for l in ultimas)
    agora = ultimas[0]["consultado_em"]
    print(f"Reenviando {len(ultimas)} resultados da consulta de {agora} (0 buscas no SerpAPI)")
    print(resumo_markdown(agora, ultimas, [], cfg, campea, dias))
    enviar_telegram(mensagem_telegram(agora, ultimas, [], campea, dias, campea_e_da_rodada,
                                      reenvio=True, cfg=cfg))


# ---------------------------------------------------------------- principal
def main():
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    if os.getenv("APENAS_REENVIAR", "").lower() == "true":
        reenviar_ultima(cfg)
        return
    if not os.getenv("MOCK_DIR") and not os.getenv("SERPAPI_API_KEY"):
        sys.exit("ERRO: defina o secret SERPAPI_API_KEY no GitHub.")

    adultos = cfg["adultos"]
    dias = cfg.get("janela_melhor_oferta_dias", 7)
    agora_dt = datetime.now(FUSO)
    agora = agora_dt.strftime(FMT_DATA)
    desde = agora_dt - timedelta(days=dias)
    historico = ler_historico()
    rotas = montar_rotas(cfg)
    print(f"{len(rotas)} rotas x {len(cfg['datas_ida'])} datas = "
          f"{len(rotas) * len(cfg['datas_ida'])} buscas nesta rodada")

    novas, falhas = [], []
    for (origem, ida_para, volta_de), ida in product(rotas, cfg["datas_ida"]):
        rota = nome_rota(origem, ida_para, volta_de)
        rotulo = f"{rota} {ida}"
        try:
            resp = buscar_voos(cfg, origem, ida_para, volta_de, ida)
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

        linha = {"consultado_em": agora, "rota": rota, "origem": origem,
                 "destino_ida": ida_para, "volta_de": volta_de, "ida": ida,
                 "volta": cfg["data_volta"], "adultos": adultos, **op}
        preco = op["preco_por_pessoa"]
        linha["alerta"] = motivo_alerta(cfg, preco, precos_anteriores(historico, rota, ida))
        linha["top_janela"] = melhor_da_janela(preco, precos_anteriores(historico, rota, ida, desde))
        novas.append(linha)
        print(f"{selos(linha)}{rotulo}: {brl(preco)}/pessoa "
              f"(total {brl(op['preco_total'])}, {op['companhias']})")

    # 🛒 vendedor + horários da volta da melhor oferta da rodada (+2 buscas)
    agendado = os.getenv("GITHUB_EVENT_NAME", "") == "schedule" or \
        os.getenv("INCLUIR_VENDEDOR", "").lower() == "true"
    if novas and cfg.get("buscar_vendedor", True) and (
            agendado or not cfg.get("vendedor_somente_agendado", True)):
        melhor = min(novas, key=lambda x: x["preco_por_pessoa"])
        try:
            buscar_vendedores(cfg, melhor)
        except Exception as erro:  # não derruba a rodada
            falhas.append(f"vendedor da melhor oferta: {erro}")
    elif novas:
        print("(vendedor não consultado: só nas rodadas agendadas, para poupar a cota)")

    if novas:
        gravar_historico(novas)

    campea = campea_da_janela(historico, novas, desde)
    campea_e_de_hoje = campea is not None and any(campea is l for l in novas)

    resumo = resumo_markdown(agora, novas, falhas, cfg, campea, dias)
    print("\n" + resumo)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(resumo + "\n")

    tem_novidade = any(l["alerta"] or l["top_janela"] for l in novas)
    if novas and (tem_novidade or cfg.get("telegram_resumo_em_toda_rodada", True)):
        enviar_telegram(mensagem_telegram(agora, novas, falhas, campea, dias, campea_e_de_hoje,
                                          cfg=cfg))

    # nenhuma busca deu certo = execução vermelha (o GitHub manda e-mail de falha)
    if not novas:
        sys.exit(1)


if __name__ == "__main__":
    main()
