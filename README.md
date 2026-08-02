# Spotter API Demo, Routing and Fuel Planning

A small Django REST API that returns a truck route, cost-effective fuel stops, and an estimated
fuel bill for journeys within the United States.

## Design

Fuel data is prepared once, before serving traffic. The `import_fuel_prices` command streams
[the supplied CSV](resources/fuel-prices-for-be-assessment.csv) into indexed database rows in
batches of 500. It:

- removes exact duplicate rows;
- normalizes and validates source values; and
- derives station coordinates using the US Census batch geocoder, with GeoNames postal-place
  coordinates as a fallback.

The request path queries the prepared station table and never opens or parses the source CSV.

On a request, an indexed bounding-box query selects possible stations. A grid built from route
samples then rejects stations outside the configured 20-mile corridor in effectively linear time.
The planner uses dynamic programming over progress-sorted stations to minimize estimated fuel cost
while enforcing the 500-mile range on every leg. It includes the round-trip distance from the route
to each station.

OpenRouteService was selected because its free standard plan includes truck routing, US-constrained
geocoding, route geometry, and sufficient daily quotas. A new address pair uses exactly three calls:
two geocodes and one route. The directions request uses HeiGIT's current base JSON endpoint:

```text
POST https://api.heigit.org/openrouteservice/v2/directions/driving-hgv
```

HeiGIT returns the route geometry as an encoded polyline. The API decodes it locally and exposes a
GeoJSON `LineString`, avoiding a second provider call and avoiding the unsupported `/geojson` suffix
on the current gateway. Geocodes are cached for 30 days and routes for six hours, so repeated
requests do not call the provider. Do not configure the legacy `api.openrouteservice.org` hostname,
which is scheduled for retirement on August 24, 2026.

Sources: [OpenRouteService API](https://openrouteservice.org/dev/),
[free plan](https://openrouteservice.org/plans/),
[API restrictions](https://openrouteservice.org/restrictions/),
[US Census batch geocoder](https://geocoding.geo.census.gov/geocoder/Geocoding_Services_API.html),
and [GeoNames data](https://download.geonames.org/export/zip/) (CC BY 4.0).

## Setup

Python 3.12 or newer is required. Django is constrained to the latest stable 6.0 patch series.

```bash
python3.14 -m venv .venv
source .venv/bin/activate
pip install -e '.[dev]'
cp .env.example .env
```

Create a free HeiGIT API key, add it to `.env`, and export the file before starting Django:

```bash
set -a
source .env
set +a
```

Then prepare the database:

```bash
python manage.py migrate
python manage.py import_fuel_prices resources/fuel-prices-for-be-assessment.csv --geocode
python manage.py runserver
```

`--geocode` takes roughly two minutes because the Census service processes the full batch. It is an
idempotent data-preparation command, not an application startup task. `--replace` is available when
a complete replacement is intentional. SQLite is the zero-configuration default; set
`DATABASE_URL=postgresql://...` for PostgreSQL.

## API

`POST /api/v1/route-plans/`

```json
{
  "start": "Chicago, IL",
  "finish": "Los Angeles, CA"
}
```

The response contains normalized start and finish points, route distance and duration, a GeoJSON
`LineString` ready for a map client, provider attribution, fuel stops with coordinates and prices,
estimated gallons, and estimated cost in USD. Invalid input returns `400`, unresolved US locations
return `422`, provider failures return `502`, and an infeasible fuel plan returns `503`.

The client should render `route.geometry` directly as GeoJSON. OpenRouteService returns encoded
geometry internally, but that provider representation is not exposed by this API.

### Routing configuration

```dotenv
ORS_API_KEY=your-heigit-api-key
ORS_BASE_URL=https://api.heigit.org
ORS_PROFILE=driving-hgv
```

Restart the Django process after changing these values. A `502 routing_provider_error` means the
request failed at the external geocoding or directions boundary; confirm the key is active and that
`ORS_BASE_URL` has not been changed to the legacy OpenRouteService hostname.

### Assumptions

- The vehicle achieves 10 MPG and has a 500-mile range (a 50-gallon usable tank).
- Retail prices are USD per gallon.
- Since the source file has no price at the exact origin, the first leg's fuel is valued at the first
  selected station's price. The estimate covers the whole journey, including station detours.
- City-level fallback coordinates are an approximation. Exact Census matches are preferred, and the
  corridor is intentionally wide enough to tolerate normal city-center displacement.
- The returned geometry is the requested “map”; rendering and map tiles belong in the client.

## Verification

```bash
ruff check .
python manage.py makemigrations --check --dry-run
coverage run manage.py test
coverage report
python manage.py check --deploy
```
