import csv
from pathlib import Path

from scripts import merge_matched_coordinates as compiler


def write_matches(path, data):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(compiler.FIELDS[:5])
        writer.writerows((identity, latitude, longitude, f"https://example.com/{identity}", "fixture")
                         for identity, latitude, longitude in data)


def test_merge_keeps_reviewed_order_and_rejects_conflicts(tmp_path, monkeypatch):
    root = Path(__file__).resolve().parents[2]
    prices = root / "data/fuel-prices-for-be-assessment.csv"
    boundary = tmp_path / "boundary.json"
    boundary.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(compiler, "validate_geography", lambda _: None)
    monkeypatch.setattr(compiler, "state_for_coordinate", lambda *_: "OK")
    operator = tmp_path / "operator.csv"
    first = tmp_path / "first.csv"
    second = tmp_path / "second.csv"
    write_matches(operator, [("7", 36.5, -95)])
    write_matches(first, [("7", 36.9, -95), ("7705", 36, -94), ("64682", 35.25, -99.6),
                          ("421", 36, -95)])
    write_matches(second, [("64682", 35.251, -99.6), ("421", 36.5, -95)])
    rows, report = compiler.merge([first, second], boundary, operator, prices)
    assert [(row["opis_id"], row["latitude"]) for row in rows] == [("64682", "35.25")]
    assert report["excluded"] == {"kept_existing_operator_location": 1, "state_mismatch": 1,
                                  "conflicting_sources": 1}
