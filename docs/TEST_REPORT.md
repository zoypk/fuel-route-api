# Release 1.5.0 verification

The complete release gate passed on 2026-12-15 using fresh real-data preparation,
public OSRM, and live map tiles. Ruff, compilation, Django system/migration checks,
1,384 core tests, 518 subtests, and 72 Django integration tests passed.
The real Django form-to-map browser test verified the new savings display and
arrival/departure range. Four real-route browser checks passed at desktop and
390-pixel widths with visible route overlays, loaded tiles, and no JavaScript errors.

The wider-corridor regression verifies a previously missed cheaper station with
the third and final routing call. The synthetic case falls from $90.00 to $31.60.
Alternative failures preserve the road-verified incumbent. A repair cannot also
start an optional cost comparison. The baseline comparison uses the same road
itinerary, initial fuel, and ending fuel and makes no routing calls. It is nullable
on comparison failure, and estimated-price baselines are explicitly marked.

## Current live matrix

| Route | Stops | Purchases | Baseline saving | Cold | Repeat | Calls cold/repeat |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Los Angeles, CA → Oklahoma City, OK | 7 | $269.60 | $17.73 | 6.75 s | 99 ms | 3/0 |
| New York, NY → Chicago, IL | 2 | $96.40 | $3.98 | 2.69 s | 125 ms | 3/0 |
| Seattle, WA → Denver, CO | 7 | $279.91 | $3.05 | 4.64 s | 132 ms | 3/0 |
| Miami, FL → Atlanta, GA | 3 | $54.75 | $0.19 | 2.83 s | 62 ms | 3/0 |
| Dallas, TX → Minneapolis, MN | 3 | $131.66 | $1.78 | 4.25 s | 104 ms | 3/0 |
| Boston, MA → Richmond, VA | 1 | $16.39 | $0.00 | 5.13 s | 150 ms | 3/0 |
| Los Angeles, CA → San Diego, CA | 0 | $0.00 | $0.00 | 2.53 s | 17 ms | 1/0 |
| Los Angeles, CA → Portland, OR | 3 | $273.73 | $48.60 (estimated) | 3.71 s | 330 ms | 3/0 |

Baseline saving compares purchase schedules on each returned itinerary against
filling at each visited station, capped at fuel needed to finish. It is not a
comparison against the previous release, other road routes, or peer software.
These single-run timings depend on provider, host, and network conditions.
CSV coverage remains 1,491 of 6,626 priced stations; the 5,350 additional mapped
locations use labeled regional estimates. The original CSV and coordinate files
are unchanged.

[Current verification and route responses](verification/v1.5.0/acceptance.json)

---

# Previous release evidence (1.4.2)

**Release gate passed on 2026-12-15.** The run used the bundled station files, a fresh Django data directory, the public OSRM service, and live Leaflet tiles.

The assessment CSV contains 6,626 distinct priced US stations. The bundle locates 1,491 (22.50%) across all 48 priced states. Other CSV stations are excluded from station selection.
The fallback adds 5,350 independently mapped diesel locations with clearly marked regional estimates in the contiguous US.

| Route | Stops | New fuel purchases | Pricing | First request | Cached repeat |
| --- | ---: | ---: | --- | --- | --- |
| Los Angeles, CA → Oklahoma City, OK | 6 | $269.52 | Assessment CSV | 3.03 s, 3 calls | 184 ms, 0 calls |
| New York, NY → Chicago, IL | 2 | $96.40 | Assessment CSV | 2.92 s, 3 calls | 166 ms, 0 calls |
| Seattle, WA → Denver, CO | 7 | $279.91 | Assessment CSV | 3.12 s, 3 calls | 187 ms, 0 calls |
| Miami, FL → Atlanta, GA | 3 | $54.35 | Assessment CSV | 2.59 s, 3 calls | 86 ms, 0 calls |
| Dallas, TX → Minneapolis, MN | 3 | $131.66 | Assessment CSV | 3.38 s, 3 calls | 137 ms, 0 calls |
| Boston, MA → Richmond, VA | 1 | $16.39 | Assessment CSV | 3.12 s, 3 calls | 177 ms, 0 calls |
| Los Angeles, CA → San Diego, CA | 0 | $0.00 | No purchases | 1.00 s, 1 call | 19 ms, 0 calls |
| Los Angeles, CA → Portland, OR | 3 | $273.73 | Includes estimates | 3.53 s, 3 calls | 484 ms, 0 calls |

Each API journey passed the independent fuel ledger. Chromium passed 4 live map checks, including a zero-stop trip and estimated-price labeling. Timings are observations from one run.

Ruff, Django system and migration checks, 1,370 core tests, 518 subtests, 71 Django integration tests, and the synthetic form-to-map flow also passed. The equal-price regression uses two stops over 1,500 miles.

The benchmark figures apply to the verified routes and the bundled inputs. The estimates are regional benchmarks and route verification checks road legs to mapped locations. Pump access and current retail prices can vary.

## Response compression

The gzip update passed the framework checks and the live compressed map check.
For the same saved Los Angeles to Portland route on Pavill, the API response
transferred 90,404 bytes with gzip instead of 295,756 bytes. The saved map
transferred 93,667 bytes instead of 325,298 bytes. The decoded JSON and HTML
matched the original responses byte for byte. Clients can request an
uncompressed response with `Accept-Encoding: identity` or `gzip;q=0`.

## Planner and results polish

Chromium verified the updated planner and saved results on Pavill at desktop
and 390-pixel mobile widths. The route line and eight markers were visible on
the six-stop trip, and the mobile view showed all four purchase values for
each stop without horizontal scrolling. Keyboard activation of a stop opened
its map popup. The separate estimated-price example still showed its estimate
labels and live map tiles.

[Machine-readable verification](verification/acceptance.json) · [Coverage details](verification/data/coverage.json) · [Compression verification](verification/compression.json) · [UI verification](verification/ui-polish.json)
