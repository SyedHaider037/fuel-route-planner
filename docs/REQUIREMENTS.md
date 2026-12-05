# Requirements

"Must" is required. "Should" is done if it costs little.

## Assumptions
- **A1.** The truck starts with a full tank (500 miles of fuel). That fuel is not charged. A setting, `START_TANK_FREE` (default `true`), turns this off: when it is `false`, the fuel in the starting tank is charged at the price of the first stop.
- **A2.** The truck arrives at the finish with an empty tank. Fuel is bought only for the miles it has to drive.
- **A3.** A stop's position is its city's position: the centre point (internal point) of its city in the US Census Gazetteer places file. The street address and exit are not used.
- **A4.** The route is fixed: it is the one route OpenRouteService returns for a truck (`driving-hgv`). The detour from the route to a stop is ignored.
- **A5.** Prices are the ones in `data/fuel_prices.csv` and do not change during a trip.
- **A6.** Range and fuel economy are settings: `FUEL_RANGE_MILES = 500` and `FUEL_MPG = 10`.

## Functional requirements

### Input
- **F1.** The endpoint is `POST /api/route/` with a JSON body `{"start": "<location>", "finish": "<location>"}`.
- **F2.** Each location is free text in the USA, such as `"Chicago, IL"` or `"1600 Pennsylvania Ave, Washington, DC"`.
- **F3.** A location written as "City, ST" (a two-letter state code) is looked up in the local Census places data, with no API call. Any other text is geocoded with OpenRouteService, limited to the US.

### Output
- **F4.** A successful response is `200` with (the values are illustrative):
  ```json
  {
    "start":  {"query": "Chicago, IL", "lat": 41.88, "lng": -87.63},
    "finish": {"query": "Dallas, TX",  "lat": 32.78, "lng": -96.80},
    "route":  {"distance_miles": 967.4, "geometry": {"type": "LineString", "coordinates": [[-87.63, 41.88], "..."]}},
    "fuel_stops": [
      {"id": 7, "name": "WOODSHED OF BIG CABIN", "address": "I-44, EXIT 283 & US-69",
       "city": "Big Cabin", "state": "OK", "lat": 36.54, "lng": -95.22,
       "mile": 487.3, "price_per_gallon": 3.007, "gallons": 46.74, "cost": 140.56}
    ],
    "total_gallons": 46.74,
    "total_fuel_cost": 140.56,
    "assumptions": {"range_miles": 500, "mpg": 10, "start_tank_free": true},
    "map_url": "/?start=Chicago%2C+IL&finish=Dallas%2C+TX"
  }
  ```
  The `geometry` is GeoJSON, with coordinates as `[lng, lat]`.
- **F5.** `fuel_stops` are ordered by `mile`, which is the distance along the route. Only stops where fuel is bought are listed.
- **F6.** Money is in US dollars. Each stop's `cost` is rounded to cents, and `total_fuel_cost` is the sum of the rounded stop costs. Gallons and miles are rounded to 2 and 1 decimal places.
- **F7.** A trip shorter than the range returns an empty `fuel_stops` list and a total of `0.00` when `START_TANK_FREE` is on.
- **F8.** `GET /` serves a map page. It takes `start` and `finish` from the form or the query string, calls the API, and draws the route, the fuel stops (with price and gallons in popups) and the total.

### Fuel plan
- **F9.** Only stops within `STOP_CORRIDOR_MILES` (default 10) of the route line are considered.
- **F10.** The plan uses the cheapest-fuel-ahead greedy method (see ARCHITECTURE.md). The tank never holds more than the range, and never runs below zero between stops.
- **F11.** If any gap along the route (start to the first stop, between stops, or the last stop to the finish) is longer than the range, the request fails with `422 NO_FUEL_IN_RANGE`, and the message gives the mile where the gap starts.

### Errors
- **F12.** Every error has the shape `{"error": {"code": "<CODE>", "message": "<plain text>"}}`.

| Case | Status | Code |
|------|--------|------|
| The body is not JSON or not an object | 400 | `INVALID_REQUEST` |
| `start` or `finish` is missing, empty, not a string, or over 200 characters | 400 | `INVALID_REQUEST` |
| `start` and `finish` resolve to the same point | 400 | `INVALID_REQUEST` |
| A location is not found or is outside the USA | 422 | `LOCATION_NOT_FOUND` |
| OpenRouteService finds no route | 422 | `NO_ROUTE` |
| A gap with no fuel is longer than the range | 422 | `NO_FUEL_IN_RANGE` |
| OpenRouteService times out | 504 | `UPSTREAM_TIMEOUT` |
| OpenRouteService returns an error or a bad response, or is over its quota | 502 | `UPSTREAM_ERROR` |
| The API key is missing, or anything unexpected | 500 | `INTERNAL_ERROR` (logged, with no details in the response) |

### Data preparation
- **F13.** A management command, `prepare_stops`, turns `data/fuel_prices.csv` plus the Census places file into `data/stops.csv` (one row per clean stop, with coordinates) and `data/us_places.csv` (city, state, lat, lng, used for F3). Both output files are committed, so the API never needs the command to run.
- **F14.** Cleaning:
  - Trim names, addresses and cities, and collapse repeated spaces. Upper-case state codes.
  - Two rows are the same stop if they have the same OPIS ID, or the same normalised address, city and state. Keep the lowest price.
  - Flag a price that is not a number, or is outside $1.00–$10.00 per gallon. Flagged rows are left out of `stops.csv`.
  - Drop rows whose state is not a US state or DC.
- **F15.** Coordinates are matched on normalised city plus state. Normalising lowercases, removes punctuation, expands `St`, `Ft` and `Mt` to `Saint`, `Fort` and `Mount`, and drops Census type words (city, town, village, borough, CDP). Cities that do not match are looked up in a short hand-made list, `data/city_fallbacks.csv`. Stops still unmatched are left out.
- **F16.** The command prints a report: rows read, duplicates removed, prices flagged, non-US rows dropped, matched, from fallback, and unmatched (with names). At least 98% of the clean stops must get coordinates.

## Non-functional requirements
- **N1. Map API budget:** at most 3 OpenRouteService calls per request (2 geocodes and 1 directions call). With "City, ST" input it is exactly 1, and a cached request makes 0.
- **N2. Performance:** the server's own work (stop search and planning) takes under 200 ms for a coast-to-coast route. The full request takes under 3 seconds, excluding an unusually slow OpenRouteService. A cached repeat takes under 100 ms.
- **N3. Startup:** the stop index and the places table load once per process, in under 1 second.
- **N4. Caching:** geocode results and routes are cached in Django's cache (local memory by default) for 24 hours, keyed by the normalised text and by coordinates rounded to 4 decimal places.
- **N5. Timeouts:** every outbound HTTP call has a timeout (`ORS_TIMEOUT_SECONDS`, default 15).
- **N6. Configuration:** `SECRET_KEY`, `DEBUG`, `ALLOWED_HOSTS` and `ORS_API_KEY` come from environment variables, with `.env` supported locally. `.env` is never committed, and `.env.example` documents each variable. A missing `ORS_API_KEY` fails only the calls that need it, not startup.
- **N7. Security:** the API key never appears in a response or a log. Input length is capped (F12). `DEBUG` is off by default.
- **N8. Dependencies:** kept small: Django, Django REST Framework, requests, numpy, python-dotenv, gunicorn, plus pytest and pytest-django for development.

## Test requirements
- **T1.** All tests run offline: OpenRouteService is mocked and no API key is needed.
- **T2. Data preparation:** a small CSV fixture covers trimming, both duplicate rules, keeping the lowest price, odd-price flagging, non-US rows, name normalisation, and the fallback list.
- **T3. Stop index:** a synthetic route checks the corridor filter, the mile marker of each stop, and the order of the stops.
- **T4. Fuel planner:** hand-calculated cases cover a trip under the range (no stops), a cheaper stop ahead (buy just enough), no cheaper stop ahead (fill up), a gap longer than the range (error), `START_TANK_FREE` off, and the invariants: fuel stays between 0 and the range, total = the sum of the stop costs, and gallons bought = (distance − free starting fuel) / mpg.
- **T5. Route client:** request shape, call count for "City, ST" input (1 call), cache hit (0 calls), timeout, HTTP error, no-route response, and malformed JSON.
- **T6. API:** a happy path with the full response shape, and one test per error row in F12.
- **T7.** `python manage.py check` and the tests pass in CI on every push.
