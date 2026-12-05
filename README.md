# Fuel Route Planner API

A Django REST API that takes a start and a finish location in the USA and returns:

1. **the route**, as a GeoJSON line ready to draw on a map (plus a link to a map page that draws it);
2. **the cheapest fuel stops along it**, with the gallons and cost at each;
3. **the total fuel cost** of the trip.

The truck has a 500-mile range and does 10 miles per gallon. Prices come from `data/fuel_prices.csv` (OPIS truck stops). The route comes from the free OpenRouteService API, called **once** per request for "City, ST" input and never more than three times. Repeated requests are cached.

- **Speed:** a New York to Los Angeles request (2,793 miles) takes about 2 seconds, almost all of it the single routing call. A repeat takes under 0.1 s. The server's own work (finding stops along the route and planning the fuel) takes about 40 ms.
- **Docs:** [PRD](docs/PRD.md) · [Requirements](docs/REQUIREMENTS.md) · [Architecture](docs/ARCHITECTURE.md) · [Tasks](docs/TASKS.md)

---

## How it works

```
POST /api/route/ {"start": "New York, NY", "finish": "Los Angeles, CA"}
  1. Resolve both places: "City, ST" from local Census data (no API call); other text via the ORS geocoder
  2. One OpenRouteService directions call (truck profile, GeoJSON line)                  [cached 24 h]
  3. Find the fuel stops within 10 miles of the line, with each stop's mile along the route
  4. Plan the purchases: cheapest fuel ahead (greedy, optimal for a fixed route)
  5. Return the route, the stops to buy at, the totals and a map link
```

**Fuel planner.** At each stop: if a cheaper stop is within range, buy just enough fuel to reach the nearest one. Otherwise, fill the tank and drive to the cheapest stop within range. The finish counts as the cheapest point, so the truck arrives empty. On a fixed route this choice is provably optimal, so no graph search such as Dijkstra is needed. The tests check it against a brute-force search on 200 random routes. See [Architecture](docs/ARCHITECTURE.md#fuel-planner-cheapest-fuel-ahead-greedy).

**Stop data.** The price list has no coordinates, so `prepare_stops` cleans it once, offline, and gives each stop the centre point of its town. The output is committed in `data/`, so the API never geocodes stops.
- **Cleaning:** trim text, merge duplicates by stop ID or address (keeping the lowest price), and keep US stops only. 8,151 rows become 6,230 stops.
- **Town positions:** the 2026 US Census Gazetteer places file, then the county-subdivisions file, then a one-time OpenRouteService geocoding pass for the rest.
- **Result:** 6,220 stops placed (99.8%). The other 10 are listed in `data/unplaced_stops.csv`.

---

## Run it on Windows (cmd)

Requirements: Python 3.12 or newer (developed on 3.14), and a free OpenRouteService API key from [account.heigit.org](https://account.heigit.org).

```cmd
git clone <repo-url> spotter-fuel-route
cd spotter-fuel-route
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
copy .env.example .env
notepad .env
python manage.py runserver
```

In `.env`, set your `ORS_API_KEY` and your own `DJANGO_SECRET_KEY`.

Then:

- **Map page:** open http://127.0.0.1:8000/, type a start and a finish, and press **Plan fuel stops**.
- **API:** `POST http://127.0.0.1:8000/api/route/` (see below, or import the Postman collection).
- **Tests:** `pytest` runs 340 tests offline (OpenRouteService is mocked, so no key is needed). `python manage.py check` runs Django's checks.

### With Docker

```cmd
copy .env.example .env
docker compose up --build
```

This serves the same app on port 8000 with gunicorn and DEBUG off.

### Settings (`.env`)

Copy `.env.example` to `.env`. `.env` is ignored by git and never baked into the Docker image.

| Variable | Purpose |
|----------|---------|
| `DJANGO_SECRET_KEY` | Django secret key. Required unless `DJANGO_DEBUG` is on. |
| `DJANGO_DEBUG` | Debug mode (`true` or `false`). Off when not set. |
| `DJANGO_ALLOWED_HOSTS` | Comma-separated host names the server answers to. |
| `ORS_API_KEY` | OpenRouteService API key. Without it, "City, ST" and "lat,lng" trips are routed by the OSRM demo fallback, and free text returns 503 `GEOCODER_UNAVAILABLE`. |
| `ORS_TIMEOUT_SECONDS` | Timeout for each OpenRouteService call. |
| `API_THROTTLE_RATE` | Requests allowed per client IP, such as `30/min` (the default). |
| `FUEL_RANGE_MILES` | Miles the truck can drive on a full tank. |
| `FUEL_MPG` | Miles per gallon. |
| `STOP_CORRIDOR_MILES` | How far from the route line a stop may be and still count. |

### Postman

Import `postman/fuel-route.postman_collection.json`. Its `base_url` variable is `http://127.0.0.1:8000`. It has five requests: a successful trip, the same trip again (cached), a location not found, no route, and a missing field. Each one has test scripts, so **Run collection** shows green when everything works.

---

## API

### `POST /api/route/`

Request (`Content-Type: application/json`):

```json
{"start": "New York, NY", "finish": "Los Angeles, CA"}
```

Each location can be "City, ST" (resolved locally, with no API call), "lat,lng" coordinates inside the USA (used as given, no API call), or any US address, ZIP code or place name (geocoded once). A geocoder answer that matches only part of the text (for example "Toronto, Canada", which would otherwise become Toronto, Ohio) is refused as not found. Each location is at most 200 characters.

Response `200`, shortened from a real run:

```json
{
  "summary": {"distance_miles": 2793.0, "total_gallons": 279.3, "total_fuel_cost": 831.12, "fuel_stop_count": 10},
  "start":  {"query": "New York, NY",    "lat": 40.662712, "lng": -73.938677},
  "finish": {"query": "Los Angeles, CA", "lat": 34.019394, "lng": -118.410825},
  "start_tank": {"gallons": 50.0, "price_per_gallon": 3.099, "cost": 154.95,
                 "priced_at": {"basis": "cheapest stop within 25 miles of the start",
                               "stop": {"id": 62790, "name": "7-ELEVEN #40084", "city": "Palisades Park", "state": "NJ", "miles_from_start": 13.1}}},
  "fuel_stops": [
    {"id": 72781, "name": "SHEETZ #774", "address": "I-70 & SR-83", "city": "New Concord", "state": "OH",
     "lat": 39.993658, "lng": -81.738064, "mile": 471.2, "distance_from_route_miles": 0.9, "detour_miles": 1.8, "detour_cost": 0.55,
     "price_per_gallon": 3.059, "gallons": 6.5, "cost": 19.88},
    "... 10 stops in all, ordered by mile ..."
  ],
  "assumptions": {"range_miles": 500.0, "mpg": 10.0, "start_price_radius_miles": 25},
  "meta": {"ors_calls": 1, "cached": false, "server_ms": 1811},
  "map_url": "http://127.0.0.1:8000/?start=New+York%2C+NY&finish=Los+Angeles%2C+CA",
  "route": {
    "distance_miles": 2793.0,
    "geometry": {"type": "LineString", "coordinates": [[-73.93872, 40.6631], "... about 19,700 points ..."]}
  }
}
```

- `fuel_stops` lists only the stops where fuel is bought, in route order. `mile` is the distance along the route.
- `cost` is gallons × price, rounded half-up to cents. `start_tank` prices the fuel the truck starts with (see Assumptions). `summary.total_fuel_cost` is the start tank plus the stop costs.
- `summary` comes first and the large `route` line last. `summary.total_gallons` = distance ÷ 10 mpg, always: here 2,793 ÷ 10 = 279.3.
- `meta.ors_calls` is the number of map-API calls this request made; on a repeat it is 0 and `cached` is true. `server_ms` is the server's time for the trip.
- `distance_from_route_miles` is how far the stop's town centre is from the route line; `detour_miles` and `detour_cost` show the trip off the route and back. They are information only (see Limits).
- `map_url` opens the map page for the same trip.

### Keyless fallback (OSRM demo server)

Routing falls back to the public OSRM demo server (`router.project-osrm.org`) when `ORS_API_KEY` is empty, or when the OpenRouteService directions call times out or fails with a 5xx. It is only for points that are already resolved ("City, ST" or "lat,lng"; free text still needs the ORS geocoder), and only while the request has made fewer than 3 map-API calls. `meta.route_provider` says which service answered (`openrouteservice` or `osrm-demo`). The OSRM demo server is a free community service with a **car** profile, no uptime promise and a fair-use limit of about one request a second: it keeps a demo working, and must not be relied on in production. A fallback route is cached for 10 minutes instead of 24 hours.

### Errors

Every error has the shape `{"error": {"code": "...", "message": "..."}}`.

| Case | Status | Code |
|------|--------|------|
| Body is not valid JSON, or not a JSON object | 400 | `INVALID_REQUEST` |
| `start` or `finish` missing, empty, not a string, or over 200 characters | 400 | `INVALID_REQUEST` |
| `start` and `finish` are the same place | 400 | `INVALID_REQUEST` |
| Body is not sent as JSON | 415 | `INVALID_REQUEST` |
| Method other than POST | 405 | `METHOD_NOT_ALLOWED` |
| A location is not found in the USA | 422 | `LOCATION_NOT_FOUND` |
| No truck route between the points (e.g. Honolulu to Dallas) | 422 | `NO_ROUTE` |
| A stretch with no fuel stop longer than the range | 422 | `NO_FUEL_IN_RANGE` |
| More requests than `API_THROTTLE_RATE` from one IP (a `Retry-After` header says when to retry) | 429 | `THROTTLED` |
| Free text needs geocoding but the server has no `ORS_API_KEY` | 503 | `GEOCODER_UNAVAILABLE` |
| OpenRouteService timed out, and the fallback could not be used | 504 | `UPSTREAM_TIMEOUT` |
| OpenRouteService failed, answered badly, or is over its quota | 502 | `UPSTREAM_ERROR` |
| Anything unexpected (logged, no details returned) | 500 | `INTERNAL_ERROR` |

### `GET /`

The map page (Leaflet with OpenStreetMap tiles). It calls the API and draws the route, the fuel stops and the totals. It reads `?start=` and `?finish=` from the URL.

---

## Assumptions

- **The starting tank is paid for:** the truck starts with a full tank (500 miles). The fuel it burns from that tank (all of it, or the whole trip if shorter) is priced at the cheapest stop within **25 miles** of the start; if none, at the average price in the start's state; otherwise at the average of all stops. So no trip costs $0, and `total_gallons` always equals distance ÷ mpg. This price is a fixed cost, so it does not change which stops along the route are cheapest.
- **The truck arrives empty:** fuel is bought only for the miles that must be driven.
- **Stop positions are town centres, not exact addresses or highway exits.** A stop counts if its town centre is within **10 miles** of the route line (`STOP_CORRIDOR_MILES`). The corridor is that wide because a town centre can sit a few miles from the interstate. Where several stops share a town centre, only the cheapest is used.
- **The route is fixed:** it is the truck (`driving-hgv`) route OpenRouteService returns, and the plan never changes it to reach cheaper fuel.
- **Prices are fixed:** they are the ones in `data/fuel_prices.csv` and do not change during a trip.

## Limits

- **Detours are shown, not counted.** Each stop has `detour_miles` (off the route and back) and `detour_cost`, but these are not in the totals and do not change which stops are chosen: a fixed cost per stop visit would break the planner's proof of optimality (a brute-force check showed the greedy plan losing in 49 of 300 cases). Positions are town centres, so the detour itself is approximate. Totals are therefore slightly optimistic.
- **10 stops are left out** (0.2%) because no source could place their town. They are listed in `data/unplaced_stops.csv`.
- **OpenRouteService free plan:** it has a daily quota (directions requests are limited per day and per minute) and a 6,000 km maximum route length. The one-call design and the 24-hour cache keep usage low.
- **The cache is in memory per process.** It is lost on restart and not shared between servers.
- **Large responses:** the full route line is returned, about 19,700 points (roughly 600 KB) for a coast-to-coast trip.
- **Map tiles** come from OpenStreetMap's volunteer servers. That is fine for a demo, but heavy use needs a tile provider.
- **No authentication.** Requests are limited per client IP (`API_THROTTLE_RATE`, 30 a minute by default), counted in the per-process cache. Behind a reverse proxy, set DRF's `NUM_PROXIES` so the real client IP is used.

## Rebuilding the stop data (optional)

The prepared files are committed, so this is only needed if the price list changes.

1. Download and unzip the [2026 Gazetteer](https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2026_Gazetteer/) files `2026_Gaz_place_national.zip` and `2026_Gaz_cousubs_national.zip` into `data/raw/`.
2. Run:

   ```cmd
   python manage.py prepare_stops
   ```

   It rewrites `data/stops.csv`, `data/us_places.csv` and `data/unplaced_stops.csv`, and prints a report.

`python manage.py geocode_unplaced` geocodes towns that no Census file names into `data/fallback_places.csv`. It was run once and its output is committed. It only looks up towns not already in that file.

## Project layout

```
config/            Django settings (from environment variables) and URLs
fuel/
  views.py         POST /api/route/ and GET /, error mapping
  trip.py          joins the parts into one response
  places.py        "City, ST" lookup, else the ORS geocoder
  ors.py           OpenRouteService client: directions, geocoding, typed errors, cache
  stops.py         in-memory stop index: stops near a route line, with mile markers
  planner.py       cheapest-fuel-ahead greedy planner (pure Python, no Django)
  prepare.py       data cleaning and town matching used by the commands
  management/commands/prepare_stops.py, geocode_unplaced.py
  templates/fuel/map.html
  tests/           340 tests, all offline
data/              price list and the prepared, committed stop and place files
docs/              PRD, requirements, architecture, tasks, Loom script
postman/           Postman collection
```
