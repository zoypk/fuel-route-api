"""Exercise a running REAL-DATA Django app and save measured API/map evidence.

At most two API requests (normally 1–3 upstream calls, then a cached repeat).
This is not a load test of the public OSRM server. Failure is recorded, not hidden.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import time
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


from scripts.acceptance_ledger import validate_result  # noqa: E402


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--output", type=Path, default=ROOT/"var/live-evidence")
    parser.add_argument("--start", default="Los Angeles, CA")
    parser.add_argument("--finish", default="Oklahoma City, OK")
    parser.add_argument("--min-stops", type=int, default=2)
    parser.add_argument("--expect-zero-stops", action="store_true")
    pricing = parser.add_mutually_exclusive_group()
    pricing.add_argument("--expect-estimated", dest="expected_estimates", action="store_true")
    pricing.add_argument("--expect-csv-only", dest="expected_estimates", action="store_false")
    parser.set_defaults(expected_estimates=None)
    parser.add_argument("--require-cold", action="store_true",
                        help="Require upstream calls on the initial request to an isolated runtime.")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"status":"started","checked_at_utc":datetime.now(timezone.utc).isoformat(),
              "routing_network_activity_observed":False,"browser_rendering_verified":False}
    request = {"start":args.start,"finish":args.finish,
               "initial_fuel_gallons":50,"initial_fuel_price_usd_per_gallon":"3.50"}
    try:
        with httpx.Client(base_url=args.base_url.rstrip("/"), timeout=90) as client:
            readiness = client.get("/ready/")
            readiness.raise_for_status()
            assert readiness.json()["data_mode"] == "real-data"
            (args.output/"readiness.json").write_text(json.dumps(readiness.json(),indent=2)+"\n")
            results = []
            for label in ("first", "repeat"):
                start = time.perf_counter()
                response = client.post("/api/v1/routes/",json=request)
                report[label+"_http_ms"] = round((time.perf_counter()-start)*1000,3)
                report[label+"_http_status"] = response.status_code
                (args.output/(label+"-response.json")).write_text(response.text, encoding="utf-8")
                response.raise_for_status()
                result = response.json()
                ledger = validate_result(result, expected_request=request, min_stops=args.min_stops)
                estimated = ledger["includes_estimated_prices"]
                report[f"{label}_includes_estimated_prices"] = estimated
                if args.expected_estimates is not None and estimated != args.expected_estimates:
                    raise ValueError(f"{label} response contradicted the expected pricing source.")
                if args.expect_zero_stops:
                    assert result["fuel_stops"] == [], "A zero-purchase route returned fuel stops."
                report[label+"_routing_network_calls"] = result["metrics"]["routing_network_calls"]
                report[label+"_itinerary_cache_hit"] = result["metrics"]["itinerary_cache_hit"]
                report[label+"_planning_ms"] = result["metrics"]["planning_ms"]
                results.append(result)
            if args.require_cold:
                assert report["first_routing_network_calls"] > 0, "Expected a fresh route lookup."
            assert results[1]["metrics"]["routing_network_calls"] == 0
            assert results[1]["metrics"]["itinerary_cache_hit"]
            assert results[0]["id"] != results[1]["id"]
            assert results[0]["request_id"] != results[1]["request_id"]
            assert results[0]["expires_at"] != results[1]["expires_at"]
            assert results[0]["fuel"] == results[1]["fuel"]
            result = results[0]
            saved = client.get(result["result_url"])
            saved.raise_for_status()
            assert saved.json()["fuel"] == result["fuel"]
            page = client.get(result["map_url"])
            page.raise_for_status()
            assert "plan-data" in page.text
            (args.output/"map.html").write_text(page.text, encoding="utf-8")
            report.update(status="passed", request=request, map_url=str(page.url),
                          road_ledger_verified=True, framework_http_verified=True,
                          routing_network_activity_observed=report["first_routing_network_calls"]>0,
                          cold_cache_confirmed=args.require_cold,
                          note="Endpoint verification covers the fuel ledger, routing calls, and saved HTML. Tile rendering and provider identity are checked separately.")
    except Exception as exc:
        report.update(status="failed",error=str(exc))
    (args.output/"live-report.json").write_text(json.dumps(report,indent=2)+"\n")
    print(json.dumps(report,indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
