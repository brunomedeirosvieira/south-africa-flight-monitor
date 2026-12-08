import json
import os
import urllib.parse
import urllib.request
import urllib.error

API_KEY = os.environ["SERPAPI_API_KEY"]

OUTBOUND_DATES = [
    "2027-07-10",
    "2027-07-11",
    "2027-07-12",
]

RETURN_DATE = "2027-07-25"

def search_flights(outbound_date):
    params = {
        "engine": "google_flights",
        "api_key": API_KEY,
        "departure_id": "BSB",
        "arrival_id": "JNB,CPT,DUR",
        "type": "1",
        "outbound_date": outbound_date,
        "return_date": RETURN_DATE,
        "adults": "2",
        "bags": "2",
        "currency": "BRL",
        "gl": "br",
        "hl": "pt-BR",
        "sort_by": "2",
        "output": "json",
    }

    url = "https://serpapi.com/search?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url,
        headers={"User-Agent": "SouthAfricaFlightMonitor/1.0"}
    )

    with urllib.request.urlopen(request, timeout=120) as response:
        data = json.loads(response.read().decode("utf-8"))

    if "error" in data:
        raise RuntimeError(data["error"])

    return data


def main():
    print("SOUTH AFRICA FLIGHT MONITOR")
    print("Origem: BSB | Destinos: JNB, CPT, DUR")
    print("Passageiros: 2 adultos | Bagagem de mão solicitada")
    print("=" * 50)

    all_results = []

    for date in OUTBOUND_DATES:
        print(f"\nConsultando ida em {date}...")

        try:
            data = search_flights(date)

            for group in ("best_flights", "other_flights"):
                for itinerary in data.get(group, []):
                    flights = itinerary.get("flights", [])
                    if not flights:
                        continue

                    destination = (
                        flights[-1]
                        .get("arrival_airport", {})
                        .get("id", "N/A")
                    )

                    all_results.append({
                        "date": date,
                        "destination": destination,
                        "price": itinerary.get("price"),
                        "airlines": sorted(set(
                            f.get("airline", "N/A") for f in flights
                        )),
                        "duration": itinerary.get("total_duration"),
                        "stops": len(itinerary.get("layovers", [])),
                        "group": group,
                    })

            print("Consulta concluída.")

        except Exception as error:
            print(f"Erro na consulta de {date}: {error}")

    valid = [r for r in all_results if r["price"] is not None]
    valid.sort(key=lambda r: r["price"])

    print("\n" + "=" * 50)
    print("MELHORES RESULTADOS ENCONTRADOS")

    if not valid:
        print("Nenhum itinerário com preço disponível.")
    else:
        for item in valid[:10]:
            print(
                f"R$ {item['price']} | "
                f"Ida: {item['date']} | "
                f"Destino: {item['destination']} | "
                f"Companhia: {', '.join(item['airlines'])} | "
                f"Escalas: {item['stops']}"
            )

    print("\nTotal de itinerários encontrados:", len(valid))


if __name__ == "__main__":
    main()
