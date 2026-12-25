import logging
import re
from dataclasses import dataclass
from datetime import datetime

from fast_flights import FlightQuery, Passengers, create_query
from fast_flights.fetcher import fetch_flights_html
from fast_flights.parser import parse

log = logging.getLogger(__name__)

# Quote prices in SGD regardless of the runner's location (GitHub Actions
# would otherwise default to USD).
CURRENCY = "SGD"


@dataclass
class Flight:
    """Flat view of one fast_flights result, shaped for main.py's formatting."""

    name: str
    departure: str
    arrival: str
    arrival_time_ahead: str
    price: str  # e.g. 'SGD 811'


def _clock(t: tuple[int, int]) -> str:
    return datetime(2000, 1, 1, t[0], t[1]).strftime("%I:%M %p").lstrip("0")


def _to_flight(result) -> Flight:
    first, last = result.flights[0], result.flights[-1]
    days_ahead = (
        datetime(*last.arrival.date) - datetime(*first.departure.date)
    ).days
    return Flight(
        name=", ".join(result.airlines),
        departure=_clock(first.departure.time),
        arrival=_clock(last.arrival.time),
        arrival_time_ahead=f"+{days_ahead}" if days_ahead > 0 else "",
        price=f"{CURRENCY} {result.price}",
    )


def _price_value(flight) -> float:
    """Extract a numeric value from a price string like 'SGD 256'."""
    match = re.search(r"[\d,]+", flight.price)
    return float(match.group().replace(",", "")) if match else float("inf")


def _log_bad_page(html: str) -> None:
    """Describe an unparseable Google response so CI logs show what we got."""
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    lowered = html.lower()
    log.error(
        "Unparseable Google response: %d bytes, title=%r, has_ds1=%s, consent=%s, "
        "unusual_traffic=%s, captcha=%s, head=%r",
        len(html),
        title.group(1).strip() if title else None,
        "ds:1" in html,
        "consent.google" in lowered,
        "unusual traffic" in lowered,
        "captcha" in lowered or "recaptcha" in lowered,
        " ".join(html[:400].split()),
    )


def find_flights(start: str, end: str, date: str, max_stops: int = 0, top_n: int = 5):
    """Search one-way flights from start to end on date (YYYY-MM-DD).

    Returns the top_n cheapest results as Flight objects.
    """
    query = create_query(
        flights=[
            FlightQuery(date=date, from_airport=start, to_airport=end, max_stops=max_stops)
        ],
        trip="one-way",
        passengers=Passengers(adults=1),
        seat="economy",
        currency=CURRENCY,
        language="en",
    )
    html = fetch_flights_html(query)
    try:
        results = parse(html)
    except Exception:
        _log_bad_page(html)
        raise
    flights = [_to_flight(r) for r in results if r.flights]
    flights = [f for f in flights if _price_value(f) != float("inf")]
    return sorted(flights, key=_price_value)[:top_n]


def find_one_way(start: str, end: str, date: str, max_stops: int = 0):
    """Cheapest one-way flight for a single date, or None.

    Google occasionally returns an empty or failed response; retry before
    giving up (an exception on the last attempt propagates to the caller).
    """
    for attempt in range(3):
        try:
            flights = find_flights(start, end, date, max_stops=max_stops, top_n=1)
        except Exception:
            if attempt == 2:
                raise
            continue
        if flights:
            return flights[0]
    return None


if __name__ == "__main__":
    import arg_parser
    import json_convertor

    start, end, date, debug = arg_parser.parse_args()
    print(json_convertor.json_prettier(find_flights(start, end, date)))
