# Architecture

## Data flow

```
                         offline, once
  fuel_prices.csv ───────┐
  Census places ─────────┤
  Census county subdivs ─┼─► prepare_stops ─► data/stops.csv          (placed stops + town-centre lat/lng)
  fallback_places.csv ───┘                 ├► data/us_places.csv      (town, state, lat, lng)
                                           └► data/unplaced_stops.csv (left out, for review)

  fallback_places.csv was made once by geocode_unplaced (1 ORS geocode per town) and is committed.

                         per request
  POST /api/route/ {start, finish}
     │
     ├─1─► resolve each location: "City, ST" → us_places (no call)
     │                            other text → ORS geocode (cached)
     ├─2─► ORS directions, driving-hgv, GeoJSON (1 call, cached)
     ├─3─► stop index: stops within the corridor → mile marker along the route
     ├─4─► fuel planner: greedy cheapest-ahead → purchases, total cost
     └─5─► JSON: route geometry, fuel stops, totals, assumptions, map_url

  GET / ─► map page (Leaflet) ─► calls POST /api/route/ ─► draws route + stops
```

A request makes 1 OpenRouteService call with "City, ST" input and at most 3 with other text. A repeated request makes none.

## Components

Django project `config`, one app `fuel`.

| Component | Where | What it does |
|-----------|-------|--------------|
| Data preparation command | `fuel/management/commands/prepare_stops.py` | Cleans the price list, adds town-centre coordinates, writes `data/stops.csv`, `data/us_places.csv` and `data/unplaced_stops.csv`, and prints a report. Runs offline. |
| One-time geocoder | `fuel/management/commands/geocode_unplaced.py` | Geocodes, once, the towns no Census file names, into `data/fallback_places.csv`. Already run; its output is committed. |
| Stop index | `fuel/stops.py` | Loads `stops.csv` once per process into numpy arrays. Given the route line, it returns the stops within the corridor, each with its mile marker. |
| Route client | `fuel/ors.py` | Resolves locations (local places table first, then ORS geocoding) and makes the directions call. Has timeouts and caching, and turns every failure into a typed error. |
| Fuel planner | `fuel/planner.py` | A pure function: (stops with miles, route distance, settings) → purchases and total. It imports nothing from Django. |
| API view | `fuel/views.py` | Validates the input, calls the parts in order, and maps errors to the error table in REQUIREMENTS F12. |
| Map page | `fuel/templates/fuel/map.html` | A static Leaflet page (loaded from a CDN, with no build step) that calls the API and draws the result. |

## Data cleaning (in `prepare_stops`)

1. **Trim:** strip names, addresses and cities, collapse repeated spaces, and upper-case state codes.
2. **Dedupe:** rows with the same OPIS ID, or the same normalised address + city + state, are one stop. Keep the row with the lowest price. For example, ID 20 appears as both "PILOT TRAVEL CENTER #1243" and "PILOT #1243".
3. **Flag odd prices:** a price that is not a number, or is outside $1.00–$10.00, is flagged in the report and left out.
4. **US only:** keep the 50 states and DC.
5. **Coordinates:** see the next section. Stops with no match are reported and left out.

## Coordinates: town centres, added once, offline

**Every stop position is the centre of its town, not the stop's exact address or exit.** The OPIS file has no coordinates, and its addresses ("I-44, EXIT 283 & US-69") cannot be geocoded reliably.

- **Sources, in order:**
  1. **Census places:** the 2026 Gazetteer places file (`2026_Gaz_place_national.txt`).
  2. **Census county subdivisions:** the 2026 Gazetteer file `2026_Gaz_cousubs_national.txt`, which covers townships and New England towns such as Edison NJ and Wrentham MA. A place wins over a subdivision with the same name.
  3. **Fallback places:** `data/fallback_places.csv`, for small unincorporated towns such as Raphine VA and Jean NV.
- **Census files:** both are pipe-delimited and public domain. The columns used are `USPS` (state), `NAME`, `ALAND`, `INTPTLAT` and `INTPTLONG`. The raw files go in `data/raw/`, which git ignores, and the README gives the download links.
- **Matching:** on normalised (town, state). Lowercase, remove punctuation and spaces, expand `st`, `ft` and `mt` to `saint`, `fort` and `mount`, and drop Census type words (city, town, village, borough, CDP, township, CCD and so on). If two places in one state normalise to the same name, keep the one with the larger land area. A few aliases cover names such as "Boise City" (Boise), "Town of Pecos" (Pecos) and "Nashville-Davidson" (Nashville).
- **Fallback file:** made once by `geocode_unplaced`, with one OpenRouteService Pelias call per town, a pause between calls, and a stop on a rate limit or error. It keeps only town-level US results in the stop's own state, whose name starts with the town asked for (this rejected "Des Arc" for Bois D Arc). Each row keeps the geocoder's label so it can be checked.
- **Coverage:** Census places alone give 95.6%, adding county subdivisions gives 97.4%, and the fallback file brings it to **99.8%** (6,220 of 6,230 clean stops). The 10 left are listed in `data/unplaced_stops.csv`.
- **Why offline:** geocoding 6,000 addresses through a free API would take thousands of calls and break free-tier limits, and the results would change from run to run. The Census files are free and have no rate limits, and only 127 towns needed the geocoder. Everything is committed, so the API never needs the raw files or the geocoder for stops.
- **Cost:** a position is the town's centre point, not the exit. That can be a few miles from the interstate, so the corridor (10 miles, a setting) is set wide enough to catch these stops.

## Finding stops near the route (stop index)

1. Make a bounding box around the route, widened by the corridor, to cut the 8k stops down to the few hundred near it.
2. Project the route and those stops to flat miles, scaling longitude by `cos(lat)` at each segment.
3. With numpy, find the distance from each stop to every route segment, and use the nearest segment, not the nearest point: ORS points can be miles apart on straight interstates. Each stop's mile marker = the miles up to that segment + its position along it.
4. Keep stops within the corridor. Where several stops share one town position, keep only the cheapest, since it is the only one the planner would pick.
5. Scale the mile markers so they match the distance ORS reports.

Rough cost: a few hundred stops × about 10k segments, run in chunks. This takes tens of milliseconds.

## Fuel planner: cheapest fuel ahead (greedy)

The nodes are the start (mile 0), the stops sorted by mile, and the finish (mile D, treated as cheaper than any stop). R is the range (500 miles). Fuel is counted in miles, and gallons = miles / mpg.

1. **Check first:** if any gap between consecutive nodes is larger than R, fail with `NO_FUEL_IN_RANGE`.
2. **At node i, with fuel f:**
   - **(a)** If a node cheaper than i lies within R miles, take the nearest such node j. Buy `max(0, (mile_j − mile_i) − f)`, just enough to reach it, then drive to j.
   - **(b)** Otherwise, fill the tank (buy `R − f`) and drive to the cheapest node within R miles.
3. **Start:** the tank is full. The planner counts that fuel as free, because it is a fixed cost that does not change which purchases are cheapest; `trip.py` prices it separately (A1) and adds it to the totals.
4. **Finish:** because it counts as cheapest, rule (a) always buys only what is needed to arrive with an empty tank.

There are at most a few hundred nodes, so a simple scan is fast enough. A monotonic stack would make it O(n) if ever needed.

### Why greedy is optimal here
The route is fixed, so the stops come in a fixed order at fixed distances. The only decision is how many gallons to buy at each stop. Cost is linear, and every mile must be covered by fuel bought at most R miles before it. An exchange argument shows greedy cannot be beaten:
- **In case (a):** any fuel bought at i beyond what reaches j could be bought at j instead, for less. There is room for it, because the truck arrives at j with that much less fuel.
- **In case (b):** i is the cheapest place to buy fuel for every mile in (i, i+R], so filling up there costs no more than any other choice. The next stop is then the cheapest one in reach.

This is the known result for the fixed-path gas station problem (Khuller, Malekian and Mestre, "To fill or not to fill", 2007).

### Why not Dijkstra
Dijkstra chooses a path through a graph. Here there is no path to choose: OpenRouteService has already fixed the route, so the problem is one-dimensional. A graph search over (stop, fuel level) states would give the same answer with more code and more time.

**Caveat:** the plan does not count the detour from the route to a stop (up to twice the corridor; it is shown per stop as `detour_miles` and `detour_cost`, see REQUIREMENTS A7, because a fixed cost per visit breaks the greedy proof) and the error from using town centre points. Cost and range are therefore slightly optimistic. This is stated in the README.

## Response layout

`POST /api/route/` answers with `summary` first (distance, total gallons, total cost, number of fuel stops), then `start`, `finish`, the priced `start_tank`, the `fuel_stops`, `assumptions`, a `meta` block and `map_url`, and the large `route` line last, so the useful part is readable at a glance. `meta.ors_calls` is the real number of map-API calls this request made, counted in the client through a per-request context variable (0 when everything came from the cache, and then `cached` is true); `server_ms` is the server's time and `route_provider` names the service that drew the route.

## Keyless fallback (OSRM)

If `ORS_API_KEY` is empty, or the ORS directions call times out or fails with a 5xx, `ors.directions` asks the public OSRM demo server for the route instead, for points that are already resolved. It only does so while the request has made fewer than 3 map-API calls, so the call budget holds. Other ORS failures (4xx, quota, no route) are reported, not retried. The OSRM demo server uses a car profile and promises no uptime, so it is a fallback for demos only, and its routes are cached for 10 minutes instead of 24 hours.

## Throttle

DRF's `AnonRateThrottle` limits each client IP to `API_THROTTLE_RATE` (default 30 a minute); a bad value stops startup. Over the limit, the API answers 429 `THROTTLED` with a `Retry-After` header. Counts live in the per-process cache, and the client IP is `REMOTE_ADDR` (`NUM_PROXIES` is 0), so a forged `X-Forwarded-For` cannot dodge the limit.

## Key decisions

| Decision | Reason |
|----------|--------|
| OpenRouteService `driving-hgv` on `api.heigit.org` | It is free and gives truck routes. The old `api.openrouteservice.org` host is shut down. |
| Ask ORS for GeoJSON geometry | Leaflet can draw it directly, and no polyline decoding is needed. |
| "City, ST" resolved from local Census data | Saves two geocoding calls, so most requests make 1 ORS call. |
| Stop coordinates added offline, and the output committed | No per-request geocoding, the same result every run, and reviewers do not need the raw file. |
| No database model for stops | 8k read-only rows fit in memory and load in milliseconds, with no migrations. |
| numpy for the projection | Fast vectorised distances with one small dependency, and no GIS stack. |
| Greedy planner as a pure function | It is optimal for a fixed route (see above), easy to test by hand, and has no Django imports. |
| Django cache for geocodes and routes (24 h) | Repeated demo requests are instant and do not use up the free quota. |
| DRF function view with one error shape `{"error": {code, message}}` | Clients handle every error the same way. |
| Leaflet from a CDN, served by Django | The route appears on a map with no frontend build. |
| Settings from environment variables (`.env` locally) | Keeps secrets out of git. The range, mpg, corridor and request rate can be changed without code edits. The starting tank is not a setting: it is always priced as its own `start_tank` line (REQUIREMENTS A1). |

## Risks

- **Coarse positions:** every stop sits at its town centre. That can put a stop just inside or just outside the corridor. County subdivisions, used only when no Census place matches, can be large, so their centre may be farther from the stop.
- **ORS free tier:** the daily quota and the maximum route length for trucks have not been checked. Caching and the 1-call design lower the risk.
- **Response size:** a coast-to-coast geometry can be more than 10k points. If the response is slow, simplify the geometry before returning it.
