# Requirements

## Assumptions
- **A1.** The truck starts with a full tank (500 miles of fuel) and arrives empty, so every mile driven is paid for: `total_gallons` always equals distance ÷ mpg, and no trip costs $0. The fuel in the starting tank (the whole tank, or the whole trip if it is shorter than the range) is priced at the cheapest stop within 25 miles of the start; if there is none, at the average price of the stops in the start's state; failing that, at the average of all stops. It is shown as its own `start_tank` line. Because that fuel is a fixed cost, its price does not change which purchases along the route are cheapest, so the planner still treats it as already in the tank.
- **A2.** The truck arrives at the finish with an empty tank. Fuel is bought only for the miles it has to drive.
- **A3.** **Every stop position is the centre of its town, not the stop's exact address or highway exit.** The centre comes from the internal point of the town in the 2026 US Census Gazetteer places file. If that file has no match, it comes from the county-subdivisions file (townships), and after that from a one-time OpenRouteService geocoding result for the town (F15). The street address and exit are not used.
- **A4.** The route is fixed: it is the one route OpenRouteService returns for a truck (`driving-hgv`). The detour from the route to a stop is shown but not planned on (A7).
- **A5.** Prices are the ones in `data/fuel_prices.csv` and do not change during a trip.
- **A6.** Range and fuel economy are settings: `FUEL_RANGE_MILES = 500` and `FUEL_MPG = 10`.
- **A7.** **Detours are shown, not planned on.** Each fuel stop reports `distance_from_route_miles` (town centre to the route line), `detour_miles` (twice that, off the route and back) and `detour_cost` (`detour_miles` ÷ mpg × the stop's price). These are not added to the totals and do not change which stops are chosen: a fixed cost per visit breaks the cheapest-fuel-ahead planner's proof of optimality (a brute-force check found the greedy plan more expensive than the true optimum in 49 of 300 random cases once visit costs were added), and the distance is only to a town centre anyway.

## Functional requirements

### Input
- **F1.** The endpoint is `POST /api/route/` with a JSON body `{"start": "<location>", "finish": "<location>"}`.
- **F2.** Each location is free text in the USA, such as `"Chicago, IL"` or `"1600 Pennsylvania Ave, Washington, DC"`.
- **F3.** A location written as "City, ST" (a two-letter state code) is looked up in the local Census places data, with no API call. Any other text is geocoded with OpenRouteService, limited to the US. Text of the form "lat,lng" inside the USA is used as given, with no API call. A geocoder answer that matched only part of the text (Pelias `match_type` "fallback", e.g. "Toronto, Canada" becoming Toronto, OH) counts as not found.

### Output
- **F4.** A successful response is `200` with (the values are illustrative):
  ```json
  {
    "summary": {"distance_miles": 967.4, "total_gallons": 96.74, "total_fuel_cost": 290.91, "fuel_stop_count": 1},
    "start":  {"query": "Chicago, IL", "lat": 41.88, "lng": -87.63},
    "finish": {"query": "Dallas, TX",  "lat": 32.78, "lng": -96.80},
    "start_tank": {"gallons": 50.0, "price_per_gallon": 3.007, "cost": 150.35,
                   "priced_at": {"basis": "cheapest stop within 25 miles of the start", "stop": {"id": 9, "...": "..."}}},
    "fuel_stops": [
      {"id": 7, "name": "WOODSHED OF BIG CABIN", "address": "I-44, EXIT 283 & US-69",
       "city": "Big Cabin", "state": "OK", "lat": 36.54, "lng": -95.22, "mile": 487.3,
       "distance_from_route_miles": 1.2, "detour_miles": 2.4, "detour_cost": 0.72, "price_per_gallon": 3.007, "gallons": 46.74, "cost": 140.56}
    ],
    "assumptions": {"range_miles": 500, "mpg": 10, "start_price_radius_miles": 25},
    "meta": {"ors_calls": 1, "cached": false, "server_ms": 1650, "route_provider": "openrouteservice"},
    "map_url": "/?start=Chicago%2C+IL&finish=Dallas%2C+TX",
    "route":  {"distance_miles": 967.4, "geometry": {"type": "LineString", "coordinates": [[-87.63, 41.88], "..."]}}
  }
  ```
  `summary` comes first and the large `route` last. `meta.ors_calls` is the number of map-API calls this request made (0 when everything came from the cache, and then `cached` is true); `server_ms` is the server's time for the trip.
  The `geometry` is GeoJSON, with coordinates as `[lng, lat]`.
- **F5.** `fuel_stops` are ordered by `mile`, which is the distance along the route. Only stops where fuel is bought are listed.
- **F6.** Money is in US dollars. Each stop's `cost` is rounded to cents, and `total_fuel_cost` is the `start_tank` cost plus the sum of the rounded stop costs. Gallons and miles are rounded to 2 and 1 decimal places.
- **F7.** A trip shorter than the range returns an empty `fuel_stops` list, and its whole cost is the `start_tank` line (never 0.00).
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
| More requests than `API_THROTTLE_RATE` from one IP | 429 | `THROTTLED` |
| Free text needs geocoding but `ORS_API_KEY` is empty | 503 | `GEOCODER_UNAVAILABLE` |
| OpenRouteService times out (and no fallback is possible) | 504 | `UPSTREAM_TIMEOUT` |
| OpenRouteService returns an error or a bad response, or is over its quota | 502 | `UPSTREAM_ERROR` |
| Anything unexpected | 500 | `INTERNAL_ERROR` (logged, with no details in the response) |

- **F17.** **Keyless fallback (demo only).** Routing falls back to the public OSRM demo server (`router.project-osrm.org`) when `ORS_API_KEY` is empty, or when the OpenRouteService directions call times out or fails with a 5xx. It is only for points that are already resolved ("City, ST" or "lat,lng"; free text still needs the ORS geocoder), and only while the request has made fewer than 3 map-API calls. `meta.route_provider` says which service answered (`openrouteservice` or `osrm-demo`). The OSRM demo server is a free community service with a **car** profile, no uptime promise and a fair-use limit of about one request a second: it keeps a demo working, and must not be relied on in production. A fallback route is cached for 10 minutes instead of 24 hours.

### Data preparation
- **F13.** A management command, `prepare_stops`, turns `data/fuel_prices.csv`, the two Census files and `data/fallback_places.csv` into three files: `data/stops.csv` (one row per placed stop, with town-centre coordinates), `data/us_places.csv` (town, state, lat, lng, used for F3) and `data/unplaced_stops.csv`. All three are committed, so the API never needs the command to run.
- **F14.** Cleaning:
  - Trim names, addresses and cities, and collapse repeated spaces. Upper-case state codes.
  - Two rows are the same stop if they have the same OPIS ID, or the same normalised address, city and state. Keep the lowest price.
  - Flag a price that is not a number, or is outside $1.00–$10.00 per gallon. Flagged rows are left out of `stops.csv`.
  - Drop rows whose state is not a US state or DC.
- **F15.** Towns are matched on normalised name plus state:
  - Normalising lowercases, removes punctuation and spaces, expands `St`, `Ft` and `Mt` to `Saint`, `Fort` and `Mount`, and drops Census type words (city, town, village, borough, CDP, township, CCD and so on).
  - The sources are tried in order: Census places, then Census county subdivisions, then `data/fallback_places.csv`.
  - The fallback file was made once by the `geocode_unplaced` command, with one OpenRouteService (Pelias) call per town and a short pause between calls. It accepts only town-level US results in the stop's own state whose name starts with the town asked for, and it stops on a rate limit or any error. The file is committed, so the run never has to repeat.
  - Stops that are still unplaced are written to `data/unplaced_stops.csv` and left out.
- **F16.** The command prints a report: rows read, non-US rows dropped, prices flagged, duplicates merged, Census matches, fallback matches, and unplaced stops (with names). The target is about 100% of clean stops placed at town-centre level. The 2026 run places 99.8% (6,220 of 6,230), and the 10 it cannot place are listed in `data/unplaced_stops.csv`.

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
- **T2. Data preparation:** a small CSV fixture covers trimming, both duplicate rules, keeping the lowest price, odd-price flagging, non-US rows, name normalisation, both Census files, the fallback file and the unplaced list. The geocoding command is tested with HTTP mocked: the state rule, the name rule, and stopping on a rate limit and resuming.
- **T3. Stop index:** a synthetic route checks the corridor filter, the mile marker of each stop, and the order of the stops.
- **T4. Fuel planner:** hand-calculated cases cover a trip under the range (no stops), a cheaper stop ahead (buy just enough), no cheaper stop ahead (fill up), a gap longer than the range (error), and the invariants: fuel stays between 0 and the range, total = the sum of the stop costs, and gallons bought = (distance − the starting tank) / mpg (the starting tank is priced separately, A1).
- **T5. Route client:** request shape, call count for "City, ST" input (1 call), cache hit (0 calls), timeout, HTTP error, no-route response, and malformed JSON.
- **T6. API:** a happy path with the full response shape, and one test per error row in F12.
- **T7.** `python manage.py check` and the tests pass in CI on every push.
