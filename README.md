# FuelRoute

FuelRoute is a Django 6.1.4 API and map for planning cost-effective refueling
stops on US road trips. It uses a 50-gallon tank and 10 mpg, giving a 500-mile
maximum range. The route response includes road geometry, an interactive map,
ordered fuel purchases, routing call counts, and total spending.

[Open the live demo](https://pavill.tail0a0343.ts.net:11443/) — access requires membership in the hosting Tailscale tailnet. For review without tailnet access, run locally using the instructions below.

## Run locally

Python 3.12 or newer is required. Create a virtual environment and activate it.
On Windows PowerShell, use `.venv\Scripts\Activate.ps1`. On macOS or Linux, use
`source .venv/bin/activate`.

```sh
python -m venv .venv
python -m pip install -r requirements.txt
python manage.py migrate
python manage.py prepare_assessment
python manage.py runserver 127.0.0.1:8000
```

Activate the environment between creating it and installing requirements.
The preparation command downloads US city and boundary data on first use and
imports the bundled price and station records. Open
[the trip planner](http://127.0.0.1:8000/). Try Los Angeles, CA to Oklahoma City, OK.

## Route API

`POST /api/v1/routes/` accepts strings in `City, ST` format or objects with
`latitude`, `longitude`, and an optional `label`.

```json
{
  "start": "Los Angeles, CA",
  "finish": "Oklahoma City, OK",
  "initial_fuel_gallons": 50,
  "initial_fuel_price_usd_per_gallon": "3.50"
}
```

Send JSON with `Content-Type: application/json`. A successful request returns
HTTP 201, route GeoJSON, `fuel_stops`, `fuel`, `map_url`, and `result_url`.
The saved results expire after 24 hours by default. The
[OpenAPI contract](docs/openapi.yaml) documents all request and response fields.

New purchases contribute to `fuel.total_money_spent_usd`. The starting fuel is
treated as prepaid. Supply its unit price to also see
`fuel.total_fuel_consumption_cost_usd` for all fuel consumed. The supplied CSV
contains a price snapshot without a timestamp or fuel grade. When multiple rows
share an OPIS ID, their average price is used.

The planner projects station locations onto the route locally, chooses
cost-effective stops, and verifies the selected road legs with OSRM. A short
trip typically needs one routing call. A longer one uses up to three, including
an optional repair or cost comparison. Identical cached requests can use zero
routing calls. The fuel calculation minimizes purchases on a fixed itinerary.
Station selection across road detours is heuristic.

Successful completed itineraries are cached for 15 minutes by validated request,
station dataset revision, fallback file contents, algorithm version, and routing
provider. Identical repeats skip spatial projection and fuel optimization as well
as routing. Each POST still creates fresh request and saved-plan IDs, map links,
and expiry timestamps. `metrics.itinerary_cache_hit` and cache age describe the
current computation; cached responses report zero routing calls and zero
routing-cache lookups. Configure `ITINERARY_CACHE_TTL_SECONDS` to change the TTL,
or set it to zero to disable this layer. TTL is capped by route-cache and plan TTLs.
Concurrent identical requests are coalesced across workers on the same host.

The bundled coordinates now match 1,686 of 6,626 CSV-priced stations (25.45%).
The 195 new matches use unique operator store numbers, city/state corroboration,
official operator URLs and state-boundary checks. They retain the original CSV
prices, and have been removed from the separate regional-estimate pool, which
now contains 5,155 stations. See the reproducible promotion workflow in
`data/assessment/README.md`; city centroids are not promoted to pump locations.

When a feasible plan leaves a routing lookup available, the planner ranks a
distinct cheaper plan from the full permitted corridor as well as station-removal
alternatives. It verifies only the best candidate and keeps the original plan
if the alternative is infeasible, times out, or costs more. Repairs and cost
comparisons share the three-call limit.

`purchase_comparison` also compares the purchase schedule with topping up at
every visited station, capped at fuel needed to finish. Both schedules use the
same verified road itinerary and the same starting and ending fuel. The map
shows this saving and the arrival/departure range at each fuel stop. Estimates
are labeled even when only the baseline buys estimated-price fuel. The comparison
adds no network calls and is not a claim of savings over every possible road route.

## Data and verification

The included station records carry coordinate provenance. The verification report
shows coverage, actual route results, and measured first and repeat request times.
Some CSV stations lack reliable coordinates, and some routes may have no
reachable priced stations. When the verified CSV stations cannot support a trip,
the planner can use mapped stations with a dated EIA regional diesel estimate.
The API and map identify these stops and mark the affected total as estimated.
Price and route availability depend on the covered locations and the routing
provider. See [data provenance](data/assessment/README.md) and the
[verification report](docs/TEST_REPORT.md).

```sh
python -m pip install -r requirements-browser.txt
python -m playwright install chromium
python scripts/submission_gate.py --live --download
```

The gate exercises the Django API, representative real drives, and live map
tiles. It uses isolated run data and saves evidence under `var/submission-gate/`.
Bundled coordinates are the default. Use `--enrich` to explicitly try additional
Overpass matches and `--min-coverage 90` to apply the optional 90% coverage floor.
Public OSRM is a free demonstration service subject to its published usage policy.
[External sources and terms](docs/SOURCES.md).
