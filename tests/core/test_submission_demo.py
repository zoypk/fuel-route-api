import csv
from decimal import Decimal as D
import hashlib
import json
from pathlib import Path
from threading import Thread
import httpx
import pytest
from planner.demo.fixture import synthetic_boundaries, osrm_response, COORDINATES
from planner.demo.server import FixtureServer
from planner.domain.errors import PlanningError
from planner.domain.prices import read_prices
from planner.domain.types import RouteInput
from planner.infrastructure.geography import state_for_coordinate
from planner.presentation import format_itinerary
from .review_samples import samples, execute
from .cache_double import MemoryBackend

ROOT = Path(__file__).resolve().parents[2]


def test_demo_provider_preserves_semicolon_separated_waypoints():
    with FixtureServer(("127.0.0.1",0)) as server:
        thread = Thread(target=server.serve_forever,daemon=True)
        thread.start()
        try:
            url=f"http://127.0.0.1:{server.server_port}/route/v1/driving/-100,36;-97,36;-94,36;-90,36"
            result=httpx.get(url,trust_env=False).json()
            assert result["code"] == "Ok"
            assert len(result["routes"][0]["legs"]) == 3
            assert server.calls == 1
        finally:
            server.shutdown();thread.join(timeout=5)


def test_demo_provider_rejects_unknown_locations():
    assert osrm_response([(0,0),(1,1)])["code"] == "NoSegment"
    assert osrm_response(COORDINATES[::-1])["code"] == "NoRoute"


def test_real_geography_validation_rejects_synthetic_fixture(tmp_path):
    path=tmp_path/"geo.json"
    path.write_text(json.dumps(synthetic_boundaries()))
    with pytest.raises(PlanningError) as error:
        state_for_coordinate(36,-100,path)
    assert error.value.code == "geography_not_ready"
    assert state_for_coordinate(36,-100,path,allow_synthetic=True) == "TX"


def test_demo_boundary_does_not_accept_arbitrary_world_locations(tmp_path):
    path=tmp_path/"geo.json"
    path.write_text(json.dumps(synthetic_boundaries()))
    with pytest.raises(PlanningError) as error:
        state_for_coordinate(0,0,path,allow_synthetic=True)
    assert error.value.code == "outside_usa"


@pytest.mark.parametrize("sample",samples(),ids=lambda s:s.name)
def test_shared_production_presentation(sample,tmp_path):
    itinerary, calls, hits=execute(sample,tmp_path,cache_backend=MemoryBackend())
    spec=RouteInput(sample.start,sample.finish,D(50),D("3.50"),3,sample.max_corridor)
    status={"stations":len(sample.stations),"located_stations":len(sample.stations),"unlocated_stations":0,"coverage_percent":100}
    result=format_itinerary(spec,itinerary,status,{"routing_network_calls":calls,"routing_cache_hits":hits})
    assert D(result["fuel"]["total_money_spent_usd"]) == sample.expected_cost
    initial_used=min(D(50),D(result["fuel"]["consumed_gallons"]))
    assert D(result["fuel"]["total_fuel_consumption_cost_usd"]) == sample.expected_cost+initial_used*D("3.50")
    assert result["route"]["fuel_feasibility_verified"]
    assert json.loads(json.dumps(result))["fuel"] == result["fuel"]


def test_prepared_coordinates_match_original_csv_and_provenance():
    source=ROOT/"data/fuel-prices-for-be-assessment.csv"
    coords=ROOT/"data/assessment/coordinates.csv"
    proof=json.loads((ROOT/"data/assessment/provenance.json").read_text())
    assert hashlib.sha256(source.read_bytes()).hexdigest()==proof["source_csv_sha256"]
    assert hashlib.sha256(coords.read_bytes()).hexdigest()==proof["coordinates_sha256"]
    prices,report=read_prices(source)
    records={r.opis_id:r for r in prices}
    rows=list(csv.DictReader(coords.open()))
    assert len(rows)==len(proof["stations"])==7
    assert report["us_stations"]==6626
    for row,evidence in zip(rows,proof["stations"]):
        r=records[row["opis_id"]]
        assert '#'+evidence["matched_chain_store_number"] in r.name
        assert r.city==evidence["csv_city"] and r.state==evidence["csv_state"]
        assert r.price==D(evidence["snapshot_price_usd_per_gallon"])
        assert float(row["latitude"])==evidence["latitude"]
        assert float(row["longitude"])==evidence["longitude"]
        assert row["source"]==evidence["source_url"]
