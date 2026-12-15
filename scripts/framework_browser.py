"""Actual Django-rendered UI over HTTP; isolated synthetic data, not live roads."""
import argparse
import json
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright


def run(base, output, executable=None):
    output.mkdir(parents=True, exist_ok=True)
    parsed = urlsplit(base)
    if parsed.hostname not in {"127.0.0.1", "localhost"}:
        raise ValueError("Framework fixture browser checks must target localhost.")
    errors = []
    with sync_playwright() as playwright:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if executable:
            kwargs["executable_path"] = executable
        browser = playwright.chromium.launch(**kwargs)
        context = browser.new_context(viewport={"width": 1440, "height": 1080})
        # External map assets must never be needed by a synthetic fixture.
        def local_only(route):
            if urlsplit(route.request.url).hostname in {"127.0.0.1", "localhost"}:
                route.continue_()
            else:
                route.abort()
        context.route("**/*", local_only)
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        page.goto(base + "/", wait_until="networkidle")
        assert page.locator(".demo-banner").is_visible()
        assert page.locator('[data-slot="card"] #route-form').count() == 1
        assert "Synthetic fixture" in page.locator("#readiness-summary").inner_text()
        page.screenshot(path=str(output / "planner-desktop.png"), full_page=True)
        with page.expect_response(lambda response: response.url.endswith("/api/v1/routes/") and response.request.method == "POST") as pending:
            page.get_by_role("button", name="Find fuel stops").click()
        response = pending.value
        assert response.status == 201
        page.wait_for_url("**/maps/**/")
        page.wait_for_function("document.getElementById('spend')?.textContent === '$140.00'")
        result = json.loads(page.locator("#plan-data").text_content())
        assert page.locator("#consumption-cost").inner_text() == "$315.00"
        assert page.locator("#comparison-title").inner_text() == "Savings: $20.00"
        assert "$160.00" in page.locator("#comparison-summary").inner_text()
        assert "Arrival range" in page.locator(".stop-range").first.inner_text()
        assert page.locator("#stop-rows tr").count() == 2
        assert "SYNTHETIC" in page.locator("#demo-banner").inner_text()
        assert result["demonstration"]["mode"] == "synthetic"
        assert result["metrics"]["routing_network_calls"] <= 3
        page.screenshot(path=str(output / "map-desktop.png"), full_page=True)
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.screenshot(path=str(output / "map-mobile.png"), full_page=True)
        assert not errors, errors
        browser.close()
    report = {"status": "passed", "django_template_engine_executed": True,
              "drf_http_executed": True, "data_mode": "synthetic-demo", "live_routing_verified": False,
              "flow": "Django form → real DRF POST → saved Django map → production JS/CSS",
              "checks": ["form rendered", "readiness visible", "form submission", "saved map navigation",
                         "exact costs", "two stops", "mobile overflow", "no JavaScript errors"],
              "javascript_errors": errors}
    (output / "browser-report.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--executable-path")
    args = parser.parse_args()
    print(json.dumps(run(args.base, args.output, args.executable_path), indent=2))
