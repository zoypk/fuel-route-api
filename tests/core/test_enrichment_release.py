import pytest
from planner.domain.enrichment import FuelPOI, match_station, parse_overpass, street_address
from planner.domain.coverage import coverage_report, CoverageError


def poi(ref="", **tags):
    return FuelPOI("node", 1, 35, -99, {"amenity": "fuel", "name": "Pilot Travel Center", "ref": ref,
        "addr:housenumber": "123", "addr:street": "North Main Street", "addr:city": "Example", **tags})


def test_exact_address_can_identify_missing_store_reference():
    result = match_station("PILOT #123", "Example", [poi()], address="123 N Main St")
    assert result[1] == "osm_exact_street_city_and_identity"


@pytest.mark.parametrize("changed", [{"ref": "456"}, {"addr:city": "Other"},
    {"addr:housenumber": "124"}, {"name": "Love's Travel Stop"}])
def test_address_never_overrides_conflicting_identity(changed):
    assert match_station("PILOT #123", "Example", [poi(**changed)], address="123 N Main St") is None


def test_ambiguous_addresses_rejected():
    assert match_station("PILOT #123", "Example", [poi(), poi()], address="123 N Main St") is None


@pytest.mark.parametrize("address", ["I-40 EXIT 200", "123 Main & First", "PO Box 3", "Main Street", "123 Main St #5", "I-40"])
def test_nonphysical_addresses_rejected(address):
    assert street_address(address) is None


@pytest.mark.parametrize("lat,lon", [(float("nan"), 0), (0, float("inf")), (91, 0), (0, 181), (True, 0)])
def test_bad_osm_coordinates_fail_closed(lat, lon):
    with pytest.raises(ValueError):
        parse_overpass({"elements": [{"type": "node", "id": 1, "lat": lat, "lon": lon, "tags": {"amenity": "fuel"}}]})


@pytest.mark.parametrize("data", [{"elements": {}}, {"elements": [1]}, {"elements": [], "remark": "timeout"},
    {"elements": [{"type": "way", "id": 1, "tags": {"amenity": "fuel"}}]}])
def test_partial_or_malformed_extracts_rejected(data):
    with pytest.raises(ValueError):
        parse_overpass(data)


def row(i, state="TX", located=True):
    return {"opis_id": i, "state": state, "latitude": 35 if located else None,
            "longitude": -99 if located else None, "source": "https://example.com/poi", "method": "reviewed"}


def test_coverage_does_not_let_one_state_hide_missing_states():
    report = coverage_report([row(i) for i in range(99)] + [row(100, "NM", False)])
    assert report["coverage_percent"] == 99
    assert report["status"] == "insufficient_coverage"
    assert report["states_without_coordinates"] == ["NM"]


def test_full_coordinates_meet_policy_not_global_optimality():
    assert coverage_report([row(1), row(2, "NM")])["status"] == "passed"


def test_missing_provenance_cannot_inflate_coverage():
    report = coverage_report([{**row(1), "source": ""}])
    assert report["located_stations"] == 0 and report["invalid_coordinate_ids"] == [1]


def test_duplicate_identity_rejected():
    with pytest.raises(CoverageError):
        coverage_report([row(1), row(1)])


@pytest.mark.parametrize("minimum", [-1, 101, float("nan")])
def test_invalid_coverage_policy(minimum):
    with pytest.raises(CoverageError):
        coverage_report([row(1)], minimum_percent=minimum)
