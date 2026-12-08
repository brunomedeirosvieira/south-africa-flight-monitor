import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

API_KEY = os.environ["SERPAPI_API_KEY"]

OUTBOUND_DATES = [
    "2027-07-10",
    "2027-07-11",
    "2027-07-12",
]

RETURN_DATE = "2027-07-25"
HISTORY_FILE = Path("data/history.json")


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


def load_history():
    if not HISTORY_FILE.exists():
        return []

    with HISTORY_FILE.open("r", encoding="utf-8") as file:
        return json.load(file)


def save_history(history):
    HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)

    with HISTORY_FILE.open("w", encoding="utf-8") as file:
        json.dump(history, file, ensure_ascii=False, indent=2)


def main():
    timestamp = datetime.now(timezone.utc).isoformat()
    history = load_history()

    successful_searches = 0
    errors = []

    print("SOUTH AFRICA FLIGHT MONITOR")
    print("BSB -> JNB / CPT / DUR")
    print("2 adultos | 2 bagagens de mão solicitadas")
    print("=" * 50)

    for date in OUTBOUND_DATES:
        print(f"\nPesquisando ida em {date}...")

        try:
            data = search_flights(date)
            successful_searches += 1

            flights_found = 0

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

                    record = {
                        "searched_at": timestamp,
                        "outbound_date": date,
                        "return_date": RETURN_DATE,
                        "destination": destination,
                        "price_brl": itinerary.get("price"),
                        "airlines": sorted(set(
                            f.get("airline", "N/A") for f in flights
                        )),
                        "duration_minutes": itinerary.get("total_duration"),
                        "stops": len(itinerary.get("layovers", [])),
                        "result_group": group,
                        "carry_on_requested": 2,
                        "booking_token": itinerary.get("booking_token"),
                    }

                    history.append(record)
                    flights_found += 1

            print(f"Consulta concluída. Itinerários: {flights_found}")

        except Exception as error:
            message = f"{date}: {error}"
            errors.append(message)
            print("ERRO:", message)

    if successful_searches == 0:
        raise RuntimeError(
            "Nenhuma consulta foi concluída. Histórico não atualizado."
        )

    save_history(history)

    print("\n" + "=" * 50)
    print("HISTÓRICO ATUALIZADO")
    print("Consultas concluídas:", successful_searches)
    print("Total de registros históricos:", len(history))
    print("Arquivo:", HISTORY_FILE)

    if errors:
        print("Consultas com erro:", len(errors))
        for error in errors:
            print(error)


if __name__ == "__main__":
    main()
