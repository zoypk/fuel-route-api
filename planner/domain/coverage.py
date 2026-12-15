"""Dataset-only coverage accounting; coverage is not a feasibility guarantee."""
from collections import Counter
import math


class CoverageError(ValueError):
    pass


def coverage_report(stations, *, minimum_percent=90.0, require_every_priced_state=True):
    """Accept dictionaries with opis_id/state/latitude/longitude/source/method.

    90% is a configurable submission evidence policy, not an assignment fact.
    Invalid or unprovenanced coordinates fail, rather than inflating coverage.
    """
    if not math.isfinite(minimum_percent) or not 0 <= minimum_percent <= 100:
        raise CoverageError("Coverage threshold must be between 0 and 100.")
    total_by_state, located_by_state, methods = Counter(), Counter(), Counter()
    identities = set()
    invalid = []
    for station in stations:
        identity = station["opis_id"]
        if identity in identities:
            raise CoverageError(f"Duplicate station identity: {identity}")
        identities.add(identity)
        state = station["state"]
        total_by_state[state] += 1
        lat, lon = station.get("latitude"), station.get("longitude")
        if lat is None and lon is None:
            continue
        try:
            valid = (not isinstance(lat, bool) and not isinstance(lon, bool)
                     and math.isfinite(float(lat)) and math.isfinite(float(lon))
                     and abs(float(lat)) <= 90 and abs(float(lon)) <= 180
                     and str(station.get("source") or "").startswith("https://")
                     and bool(station.get("method")))
        except (TypeError, ValueError, OverflowError):
            valid = False
        if not valid:
            invalid.append(identity)
            continue
        located_by_state[state] += 1
        methods[station["method"]] += 1
    total, located = sum(total_by_state.values()), sum(located_by_state.values())
    percentage = 100 * located / total if total else 0.0
    missing_states = sorted(set(total_by_state) - set(located_by_state))
    passed = bool(total and not invalid and percentage >= minimum_percent
                  and (not require_every_priced_state or not missing_states))
    return {
        "status": "passed" if passed else "insufficient_coverage",
        "total_stations": total, "located_stations": located, "unlocated_stations": total - located,
        "coverage_percent": round(percentage, 6), "invalid_coordinate_ids": invalid,
        "priced_states": len(total_by_state), "states_with_coordinates": len(located_by_state),
        "states_without_coordinates": missing_states,
        "policy": {"minimum_percent": minimum_percent, "require_every_priced_state": require_every_priced_state,
                   "source": "Explicit project submission evidence policy, not a guarantee of nationwide feasibility."},
        "by_state": [{"state": s, "total": n, "located": located_by_state[s],
                      "coverage_percent": round(100 * located_by_state[s] / n, 3)}
                     for s, n in sorted(total_by_state.items())],
        "coordinate_methods": dict(sorted(methods.items())),
        "scope": "Coordinates with provenance, not fresh prices, identity re-verification, route feasibility, or global optimality.",
    }
