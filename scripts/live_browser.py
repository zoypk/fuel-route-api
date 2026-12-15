"""Check a saved real route in Chromium: Django HTML, Leaflet geometry and tiles.

Run only after live_smoke.py. Missing tiles are a failed live-map gate, never a
successful fallback. This is a browser test, not a navigation-safety guarantee.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

FUEL_STOP_ROWS = "#stop-rows tr[data-fuel-stop]"


def run(evidence: Path, output: Path, executable: str | None = None) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    report = {"status": "failed", "checked_at": datetime.now(timezone.utc).isoformat(),
              "synthetic": False, "live_tiles_verified": False}
    errors = []
    try:
        live = json.loads((evidence / "live-report.json").read_text())
        result = json.loads((evidence / "first-response.json").read_text(encoding="utf-8"))
        if live.get("status") != "passed" or result.get("demonstration"):
            raise ValueError("A successful real-data live_smoke report is required.")
        url = live["map_url"]
        if urlsplit(url).scheme not in {"http", "https"}:
            raise ValueError("Invalid saved-map URL.")
        with sync_playwright() as playwright:
            options = {"headless": True, "args": ["--no-sandbox"]}
            if executable:
                options["executable_path"] = executable
            browser = playwright.chromium.launch(**options)
            try:
                page = browser.new_page(viewport={"width": 1440, "height": 1080})
                page.on("pageerror", lambda error: errors.append(str(error)))
                response = page.goto(url, wait_until="domcontentloaded")
                if not response or response.status != 200:
                    raise ValueError("Saved map HTML did not return HTTP 200.")
                page.wait_for_function("document.querySelector('#map.leaflet-container') !== null", timeout=30000)
                page.wait_for_function("document.querySelectorAll('#map .leaflet-tile-loaded').length > 0", timeout=30000)
                if page.locator("#map").get_attribute("data-mode") == "geometry-only":
                    raise ValueError("Geometry fallback is not a live Leaflet map pass.")
                page.wait_for_function("""({stops, distance}) => {
                    const svg = document.querySelector("#map .leaflet-overlay-pane svg");
                    if (!svg) return false;
                    const bounds = svg.getBoundingClientRect();
                    const line = svg.querySelector(".route-line");
                    const markers = [...svg.querySelectorAll(".route-endpoint, .route-fuel-stop")];
                    return bounds.width > 0 && bounds.height > 0 &&
                        (distance === 0 || line?.getTotalLength() > 0) &&
                        markers.length === stops + 2 &&
                        markers.every(marker => marker.getBoundingClientRect().width > 0);
                }""", arg={"stops": len(result["fuel_stops"]), "distance": result["route"]["distance_miles"]})
                if page.locator("#spend").inner_text() != "$" + result["fuel"]["total_money_spent_usd"]:
                    raise ValueError("Rendered spending differs from API output.")
                rows = page.locator(FUEL_STOP_ROWS)
                if rows.count() != len(result["fuel_stops"]):
                    raise ValueError("Rendered fuel-stop count differs from API output.")
                estimated = result["fuel"].get("includes_estimated_prices", False)
                if estimated:
                    if (page.locator("#spending-label").inner_text() != "Estimated purchases"
                            or page.locator("#consumption-label").inner_text() != "Estimated consumption cost"):
                        raise ValueError("The map did not label estimated totals.")
                for index, stop in enumerate(result["fuel_stops"]):
                    price_cell = rows.nth(index).locator("td").nth(2)
                    if price_cell.inner_text().endswith(" est.") != stop.get("price_estimated", False):
                        raise ValueError("The map price label differs from the API estimate flag.")
                loaded_tiles = page.locator("#map .leaflet-tile-loaded").count()
                page.screenshot(path=str(output / "desktop.png"), full_page=True)
                page.set_viewport_size({"width": 390, "height": 844})
                if not page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1"):
                    raise ValueError("Mobile page overflows the viewport.")
                if rows.count() and not rows.evaluate_all("""rows => rows.every(row =>
                    [...row.querySelectorAll(".mobile-stop-label")].length === 4 &&
                    [...row.cells].every(cell => {
                        const bounds = cell.getBoundingClientRect();
                        return bounds.width > 0 && bounds.left >= 0 && bounds.right <= innerWidth + 1;
                    })
                )"""):
                    raise ValueError("Mobile fuel-stop values overflow or lack labels.")
                page.screenshot(path=str(output / "mobile.png"), full_page=True)
                if errors:
                    raise ValueError("JavaScript errors: " + "; ".join(errors))
                report.update(status="passed", live_tiles_verified=True, loaded_tiles=loaded_tiles, route_overlay_verified=True,
                              map_url=url, django_html_verified=True, estimated_price_labels_verified=estimated,
                              scope="Rendered saved real-data response and loaded tiles; not global optimality or pump-access safety.")
            finally:
                browser.close()
    except Exception as exc:
        report["error"] = str(exc)
    report["javascript_errors"] = errors
    (output / "browser-report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--executable-path")
    args = parser.parse_args()
    result = run(args.evidence, args.output, args.executable_path)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result["status"] == "passed" else 1)
