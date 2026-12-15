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
