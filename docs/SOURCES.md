# Sources and attribution

| Data or service | Source | Role |
| --- | --- | --- |
| Assessment prices | Bundled `data/fuel-prices-for-be-assessment.csv` | Original input bytes. Prices are aggregated by OPIS ID. |
| Station coordinates | [EPA UST Finder](https://www.epa.gov/ust/ust-finder) and [DOE Alternative Fueling Stations via USDOT BTS](https://www.arcgis.com/home/item.html?id=9010c04bcdf84c36abb74e98778af579) | Public facility records matched to CSV station identities, with the specific source recorded per row. |
| Station coordinates | [AllThePlaces](https://www.alltheplaces.xyz/) and individual station records linked in the bundled data | Store locations. AllThePlaces publishes its output under CC0. |
| Supplemental price estimates | [EIA weekly on-highway diesel prices](https://www.eia.gov/petroleum/gasdiesel/) | Dated regional or state benchmarks. The API marks estimates and links the price source. |
| City lookup | [GeoNames](https://www.geonames.org/export/) | Offline city data under CC BY. |
| US boundaries | [US Census Bureau](https://www.census.gov/geographies/mapping-files/time-series/geo/cartographic-boundary.2025.html) | Local state and US endpoint validation using the 2025 cartographic boundary files. |
| Routing | [Project OSRM](https://project-osrm.org/docs/v5.24.0/api/) and [public demo terms](https://github.com/Project-OSRM/osrm-backend/wiki/Demo-server) | Road geometry and measured legs using OpenStreetMap routing data. |
| Map background | [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/) and [OSM copyright](https://www.openstreetmap.org/copyright) | Interactive tiles and visible © OpenStreetMap contributors attribution. |
| Browser map | [Leaflet 1.9.4](https://leafletjs.com/reference-versions.html) | Client map and route display. |
| Optional enrichment | [Overpass resource policy](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html) | Explicit offline refresh. Normal route requests make no geocoding or enrichment calls. |
| Framework | [Django](https://www.djangoproject.com/download/) and [Django REST Framework](https://pypi.org/project/djangorestframework/) | Pinned to Django 6.1.4 and DRF 3.18.3. |

The original price CSV is included for evaluation of the requested assessment.
The frontend includes adapted components with the original notices and license
under [frontend/vendor/starwind](../frontend/vendor/starwind/).
