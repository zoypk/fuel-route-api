from dataclasses import replace
from decimal import Decimal

from planner.domain.prices import PriceRecord
from scripts.promote_operator_coordinates import candidates, fallback_key


def station(identity="123", name="PILOT TRAVEL CENTER #0012", city="La Junta", state="CO"):
    return PriceRecord(identity, name, "I-25 exit 11", city, state,
                       Decimal(3), Decimal(3), Decimal(3), 1)


def location(**fields):
    return {"station_id": "fallback:atp:pilot_flying_j:CO:12", "address": "1 Main St",
            "city": "LaJunta", "state": "CO", "source": "https://pilotcompany.com/locations/12",
            **fields}


def test_promotes_unique_operator_number_city_state_instead_of_using_exit_as_coordinate():
    point = location()
    record = station()
    assert list(candidates([record], [point], set())) == [(record, point)]
    assert list(candidates([record], [point], {record.opis_id})) == []


def test_does_not_promote_ambiguous_operator_keys():
    point = location()
    record = station()
    assert list(candidates([record, replace(record, opis_id="456")], [point], set())) == []
    assert list(candidates([record], [point, point], set())) == []


def test_rejects_same_number_from_wrong_city_state_or_operator():
    point = location()
    for record in (station(city="Pueblo"), station(state="WY"), station(name="Chevron #12"),
                   station(name="Pilot #12 #13")):
        assert list(candidates([record], [point], set())) == []


def test_rejects_non_operator_source_and_city_only_point():
    assert fallback_key(location(source="https://example.com/locations/12")) is None
    assert fallback_key(location(source="https://pilotcompany.com/locations/13")) is None
    assert fallback_key(location(address="")) is None
    assert fallback_key(location(state="WY")) is None
