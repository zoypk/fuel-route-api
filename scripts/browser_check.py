"""Check a static preview using real production JS/CSS in an offline browser.

Uses set_content with inline assets, not an HTTP server. This intentionally does
not verify Django rendering, DRF endpoints, public Leaflet assets, or real tiles.
Optional dependency: pip install -r requirements-browser.txt.
"""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright

from live_browser import FUEL_STOP_ROWS

ROOT = Path(__file__).resolve().parents[1]


def inline_assets(preview: Path) -> str:
    html = (preview / "index.html").read_text(encoding="utf-8")
    css = (preview / "assets/app.css").read_text(encoding="utf-8")
    js = (preview / "assets/map.js").read_text(encoding="utf-8")
    return html.replace('<link rel="stylesheet" href="assets/app.css">',
                        f"<style>{css}</style>").replace(
        '<script src="assets/map.js" defer></script>', f"<script>{js}</script>")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path, default=ROOT / "var/static-preview/preview")
    parser.add_argument("--output", type=Path, default=ROOT / "var/static-preview/browser")
    parser.add_argument("--executable-path", help="Optional locally installed Chromium path.")
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    errors = []
    checks = []
    html = inline_assets(args.preview)
    with sync_playwright() as p:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if args.executable_path:
            kwargs["executable_path"] = args.executable_path
        browser = p.chromium.launch(**kwargs)
        context = browser.new_context(viewport={"width": 1440, "height": 1080}, device_scale_factor=1)
        # Offline document execution only: never request third-party assets.
        context.route("**/*", lambda route: route.abort())
        page = context.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.set_content(html, wait_until="networkidle")
        assert page.locator("#spend").inner_text() == "$140.00"
        assert page.locator("#consumption-cost").inner_text() == "$315.00"
        assert page.locator(FUEL_STOP_ROWS).count() == 2
        assert page.locator("#map svg").count() == 1
        assert "Django endpoints were NOT executed" in page.locator("#demo-banner").inner_text()
        assert page.locator("#map").get_attribute("data-mode") == "geometry-only"
        checks.append("Desktop: exact costs, two stops, static/synthetic disclaimer, SVG geometry")
        page.screenshot(path=str(args.output / "desktop.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth + 1")
        page.screenshot(path=str(args.output / "mobile.png"), full_page=True)
        checks.append("Mobile 390px: no page-wide horizontal overflow")
        # Exercise CDN failure and safe text rendering using a second document.
        fixture = json.loads((args.preview / "result.json").read_text())
        fixture.pop("demonstration", None)
        fixture["start"]["label"] = '<img src=x onerror="alert(1)">'
        start = html.index('<script id="plan-data" type="application/json">')
        end = html.index("</script>", start) + len("</script>")
        encoded = json.dumps(fixture).replace("<", "\\u003C").replace(">", "\\u003E")
        variant = html[:start] + '<script id="plan-data" type="application/json">' + encoded + "</script>" + html[end:]
        variant = variant.replace('"url": ""', '"url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png"')
        page.set_content(variant, wait_until="networkidle")
        assert page.locator("#stop-rows tr").count() == 2
        assert page.locator("#spend").inner_text() == "$140.00"
        assert page.locator("#map svg").count() == 1
        assert page.locator("#route-title img").count() == 0
        assert "<img" in page.locator("#route-title").inner_text()
        checks.append("Blocked Leaflet CDN: costs/table/geometry remain usable; labels are text, not HTML")
        fixture["fuel_stops"] = []
        fixture["fuel"]["total_money_spent_usd"] = "0.00"
        encoded = json.dumps(fixture).replace("<", "\\u003C").replace(">", "\\u003E")
        page.set_content(
            html[:start] + '<script id="plan-data" type="application/json">' + encoded + "</script>" + html[end:],
            wait_until="networkidle",
        )
        assert page.locator(FUEL_STOP_ROWS).count() == 0
        assert page.locator("#stop-rows tr").inner_text() == "Starting fuel covers this route. No purchase is needed."
        assert page.locator("#spend").inner_text() == "$0.00"
        checks.append("Zero purchases: the visible empty-state row is excluded from the fuel-stop count")
        assert not errors, errors
        browser.close()
    result = {
        "status": "passed", "checks": checks, "javascript_page_errors": errors,
        "scope": "Offline Chromium document; production JS/CSS with synthetic production-planner JSON",
        "django_template_engine_executed": False, "drf_http_executed": False,
        "live_leaflet_tiles_verified": False,
    }
    (args.output / "browser-report.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
