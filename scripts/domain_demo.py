"""Execute production planning + JSON presentation over local HTTP, NOT Django.

This fallback verification is explicitly weaker than scripts/demo.py. It uses a
shared in-memory cache double, so it does not establish native cache persistence.
It also produces a static UI preview using the production template/JS/CSS.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal as D
import json
from pathlib import Path
import shutil
import sys
import tempfile
from threading import Thread
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from planner.demo.fixture import STATIONS, mark_synthetic  # noqa: E402
from planner.demo.server import FixtureServer  # noqa: E402
from planner.domain.planning import plan_itinerary  # noqa: E402
from planner.domain.types import Point, RouteInput, Station  # noqa: E402
from planner.infrastructure.osrm import OSRMClient  # noqa: E402
from planner.presentation import format_itinerary  # noqa: E402
from tests.core.cache_double import MemoryBackend  # noqa: E402
from scripts.static_preview import expand_includes, form_preview  # noqa: E402


def write_preview(result, output):
    """Static substitution only. This is NOT Django template-engine execution."""
    output.mkdir(parents=True, exist_ok=True)
    assets = output / "assets"
    assets.mkdir(exist_ok=True)
    for name in ("map.js", "app.css", "form.js"):
        shutil.copyfile(ROOT / "planner/static/planner" / name, assets / name)
    result = deepcopy(result)
    result["result_url"] = "result.json"
    (output / "result.json").write_text(json.dumps(result, indent=2)+"\n")
    def script(data, identity):
        encoded = json.dumps(data).replace("<", "\\u003C").replace(">", "\\u003E").replace("&", "\\u0026")
        return f'<script id="{identity}" type="application/json">{encoded}</script>'
    html = expand_includes(ROOT / "planner/templates/planner/map.html")
    html = html.replace("{% load static %}", "")
    for name in ("map.js", "app.css", "form.js"):
        html = html.replace("{% static 'planner/"+name+"' %}", "assets/"+name)
    html = html.replace('{{ plan|json_script:"plan-data" }}', script(result,"plan-data"))
    html = html.replace('{{ tile_config|json_script:"tile-config" }}', script({"url":"","attribution":"Synthetic fixture"},"tile-config"))
    html = html.replace('<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">', "")
    html = html.replace('href="/"','href="./planner.html"')
    (output / "index.html").write_text(html, encoding="utf-8")
    (output / "planner.html").write_text(form_preview(), encoding="utf-8")


def run(output):
    stations = [Station(s["opis_id"], s["name"], "Invented fixture address", "Demo", "TX",
                        D(s["price"]), s["latitude"], s["longitude"], "synthetic-fixture") for s in STATIONS]
    spec = RouteInput(Point(36,-100,"Synthetic origin"),Point(36,-90,"Synthetic finish"),D(50),D("3.50"),3,10)
    status = {"revision":"synthetic", "stations":2, "located_stations":2, "unlocated_stations":0,
              "coverage_percent":100, "source_sha256":None, "import_report":{"synthetic":True}}
    backend = MemoryBackend()
    with FixtureServer(("127.0.0.1",0)) as server, tempfile.TemporaryDirectory() as temp:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        def request(_):
            started = time.perf_counter()
            router = OSRMClient(f"http://127.0.0.1:{server.server_port}",Path(temp),"FuelRoute/SyntheticDemo",
                                min_interval=0,cache_backend=backend)
            try:
                plan = plan_itinerary(spec.start,spec.finish,spec.initial_gallons,spec.corridor_miles,
                                      stations,router,max_corridor_miles=spec.max_corridor_miles)
                metrics = {"routing_network_calls":router.network_calls,"routing_cache_hits":router.cache_hits,
                           "geocoding_network_calls":0,"planning_ms":round((time.perf_counter()-started)*1000,3)}
                result = format_itinerary(spec,plan,status,metrics)
                assert result["fuel"]["total_money_spent_usd"] == "140.00"
                assert result["fuel"]["total_fuel_consumption_cost_usd"] == "315.00"
                assert [D(s["gallons_to_buy"]) for s in result["fuel_stops"]] == [D(20),D(40)]
                return result
            finally:
                router.close()
        try:
            with ThreadPoolExecutor(max_workers=4) as pool:
                cold = list(pool.map(request,range(4)))
            assert server.calls == 2
            warm = request(None)
            assert warm["metrics"]["routing_network_calls"] == 0
            assert server.calls == 2
            result = cold[0]
        finally:
            server.shutdown()
            thread.join(timeout=5)
    mark_synthetic(result, framework_executed=False)
    output.mkdir(parents=True,exist_ok=True)
    report = {"status":"passed", "scope":"Production OSRM HTTP client, geometry, planner, fuel solver and presentation; loopback fixture provider",
              "django_executed":False,"native_cache_executed":False,"live_public_routing":False,
              "concurrent_cold_requests":4,"total_actual_loopback_http_calls":2,
              "per_request_calls":[r["metrics"]["routing_network_calls"] for r in cold],
              "warm_routing_calls":0,"trip_purchases_usd":"140.00","all_consumed_fuel_cost_usd":"315.00",
              "starting_fuel_gallons":50,"assumed_starting_price_usd":"3.50"}
    (output/"domain-demo-report.json").write_text(json.dumps(report,indent=2)+"\n")
    write_preview(result,output/"preview")
    print(json.dumps(report,indent=2))
    return report


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,default=ROOT/"var/static-preview")
    run(parser.parse_args().output)
