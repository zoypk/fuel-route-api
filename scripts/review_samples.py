"""Run reproducible samples offline; never presents synthetic roads as live results."""
from decimal import Decimal as D
from pathlib import Path
import argparse
import json
import sys
import tempfile
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from planner.domain.optimizer import money  # noqa: E402
from planner.domain.planning import billed_cost  # noqa: E402
from tests.core.lp_oracle import lp_optimum  # noqa: E402
from tests.core.review_samples import samples, execute  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--memory-cache", action="store_true",
                        help="Use a test-only backend; does NOT verify Django or disk persistence.")
    args = parser.parse_args()
    results = []
    for sample in samples():
        backend = None
        if args.memory_cache:
            from tests.core.cache_double import MemoryBackend
            backend = MemoryBackend()
        with tempfile.TemporaryDirectory() as directory:
            plan, calls, _ = execute(sample, directory, cache_backend=backend)
            _, repeat_calls, hits = execute(sample, directory, cache_backend=backend)
        fuel = plan.fuel
        oracle = lp_optimum(plan.route.miles, plan.actual_offers)
        results.append({
            "name": sample.name, "data_mode": "synthetic roads, coordinates and prices; mocked upstream HTTP",
            "production_components_executed": ["OSRM response parsing", "cache coordinator", "geometric projection", "itinerary planning", "fuel solver"],
            "cache_backend": "in-memory test double; no persistence" if args.memory_cache else "Django FileBasedCache",
            "django_cache_backend_executed": not args.memory_cache,
            "django_http_endpoint_executed": False,
            "base_distance_miles": str(plan.base.miles.quantize(D("0.001"))),
            "distance_miles": str(plan.route.miles.quantize(D("0.001"))),
            "initial_gallons": "50", "initial_fuel_assumption": "prepaid",
            "fuel_stops": [{"station": p.offer.station.id, "route_mile": str(p.offer.miles.quantize(D("0.001"))),
                            "price_usd_per_gallon": str(p.offer.station.price),
                            "gallons_to_buy": str(p.gallons.quantize(D("0.000001"))), "cost_usd": money(p.exact_cost)} for p in fuel.purchases],
            "consumed_gallons": str(fuel.consumed_gallons.quantize(D("0.000001"))),
            "purchased_gallons": str(fuel.purchased_gallons.quantize(D("0.000001"))),
            "arrival_gallons": str(fuel.final_gallons.quantize(D("0.000001"))),
            "total_money_spent_usd": money(billed_cost(fuel)),
            "initial_fuel_price_assumed_for_comparison": "3.50",
            "total_consumed_fuel_value_usd_at_initial_price": money(billed_cost(fuel)+min(D(50), fuel.consumed_gallons)*D("3.50")),
            "lp_oracle_cost_usd": f"{oracle:.6f}",
            "matches_independent_oracle": abs(float(fuel.exact_cost)-oracle)<1e-7,
            "mocked_provider_calls_cold": calls, "mocked_provider_calls_repeat": repeat_calls,
            "routing_cache_hits_repeat": hits,
            "corridor_expanded": plan.corridor_expanded,
            "effective_corridor_miles": plan.effective_corridor_miles,
            "comparison_savings_usd": money(plan.cost_comparison_savings),
            "geometry": {"type": "LineString", "coordinates": plan.route.coordinates},
        })
    document = {"scope": "Offline core-pipeline validation; NOT a live API, road or browser test.", "samples": results}
    text = json.dumps(document, indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text + "\n")
    print(text)


if __name__ == "__main__":
    main()
