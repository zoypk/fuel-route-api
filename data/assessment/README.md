# Station data

- `../fuel-prices-for-be-assessment.csv` is the original price input. It contains
  8,151 rows, which the app resolves to 6,626 unique US station identities.
- `coordinates.csv` contains seven operator-verified I-40 locations. The matching
  evidence, operator links, and original hashes are in `provenance.json`.
- `matched-coordinates.csv` contains additional matches to OPIS IDs from public
  station and facility records. Each entry preserves its source URL and match
  method. `matched-provenance.json` reports the merge, coverage, and file hash.
- `fallback-stations.csv` lists additional mapped fueling locations with dated
  EIA regional diesel estimates. The planner consults these only when the
  available CSV-priced stations cannot support the trip. Supplemental locations
  have their own IDs. This data covers the contiguous states sampled by EIA.
  The map and API identify estimated prices and totals. See
  `fallback-provenance.json` for the snapshot date and exclusion rules.

The original price snapshot and the coordinate sources have different dates.
A site coordinate describes the facility location. Current operation, pump
access, and retail pricing can change. Read
[sources and attribution](../../docs/SOURCES.md) for the provider links and
[verification](../../docs/TEST_REPORT.md) for the measured coverage.

## Operator-location promotion

The earlier bundle already contained operator locations from the December 5
AllThePlaces release ([CC0](https://github.com/alltheplaces/alltheplaces#license)).
A same-operator store number, city and state identified 195 of those sites as
stations already in the OPIS price file. Their positions are checked against
Census state polygons. They now use the supplied station prices instead of EIA
estimates. No city centroid, peer file or geocoding service contributed a point.
The bundle locates 1,686 of 6,626 CSV-priced stations (25.45%) and retains 5,155
separate estimated-price locations.

To reproduce the four generated files, prepare the Census boundaries with
`manage.py bootstrap_geography`, extract the v1.5.0 data bundle, then run the
offline promotion from the repository root:

```sh
prior=$(mktemp -d)
git archive 0d0738dd4d7ea2d46bb71d1bf2730ccc987d8b7d data/assessment | tar -x -C "$prior"
python -m scripts.promote_operator_coordinates \
  --prices data/fuel-prices-for-be-assessment.csv \
  --boundaries var/us-states.geojson \
  --original "$prior/data/assessment" \
  --output "$prior/generated"
```

The generated provenance includes the input file and boundary hashes. The
normal preparation command imports the bundled results directly.
