from planner.infrastructure.estimated_prices import read_estimated_stations


def test_changed_snapshot_at_same_path_refreshes_loaded_estimates(tmp_path):
    path = tmp_path / "estimates.csv"
    header = "station_id,name,address,city,state,latitude,longitude,source,price_usd_per_gallon,price_source,price_date\n"
    row = "fallback:test,Station,1 Main St,Test,TX,36,-100,https://example.com/store,{},https://www.eia.gov/petroleum/gasdiesel/,2026-12-07\n"
    path.write_text(header + row.format("3.50"))
    first = read_estimated_stations(path)
    path.write_text(header + row.format("4.50"))
    second = read_estimated_stations(path)
    assert str(first[0].price) == "3.50"
    assert str(second[0].price) == "4.50"
