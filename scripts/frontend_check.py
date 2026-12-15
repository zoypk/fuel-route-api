"""Offline mocked-fetch form behavior; NOT Django/DRF integration evidence."""
import argparse
import json
from pathlib import Path

from playwright.sync_api import sync_playwright


def run(preview, output, executable):
    output.mkdir(parents=True, exist_ok=True)
    html = (preview / "planner.html").read_text(encoding="utf-8")
    errors, checks = [], []
    with sync_playwright() as playwright:
        kwargs = {"headless": True, "args": ["--no-sandbox"]}
        if executable:
            kwargs["executable_path"] = executable
        browser = playwright.chromium.launch(**kwargs)
        context = browser.new_context(viewport={"width": 1440, "height": 1080})
        context.route("**/*", lambda route: route.abort())
        page = context.new_page()
        page.on("pageerror", lambda error: errors.append(str(error)))
        mock = """<script>
        window.__requests = []; window.__mode = 'error';
        window.fetch = async (url, options = {}) => {
          if (url === '/ready/') return new Response(JSON.stringify({ready:true,data_mode:'real-data',checks:{prices:true},dataset:{stations:6626,located_stations:7}}), {status:200,headers:{'Content-Type':'application/json'}});
          if (url !== '/api/v1/routes/') throw new Error('Unexpected fixture URL');
          window.__requests.push(JSON.parse(options.body));
          if (window.__mode === 'error') return new Response(JSON.stringify({error:{message:'No verified fuel plan.',request_id:'sample-request'}}),{status:422,headers:{'Content-Type':'application/json'}});
          if (window.__mode === 'redirect') return new Response(JSON.stringify({map_url:'https://evil.example/maps/a/'}),{status:201,headers:{'Content-Type':'application/json'}});
          return new Response('provider unavailable',{status:502,headers:{'Content-Type':'text/html'}});
        };</script>"""
        css = (preview / "assets/app.css").read_text(encoding="utf-8")
        js = (preview / "assets/form.js").read_text(encoding="utf-8")
        html = html.replace('<link rel="stylesheet" href="assets/app.css">', f"<style>{css}</style>")
        html = html.replace('<script src="assets/form.js" defer></script>', mock + f"<script>{js}</script>")
        page.set_content(html, wait_until="networkidle")
        assert "7 of 6,626" in page.locator("#readiness-summary").inner_text()
        assert page.locator("#route-form").count() == 1
        assert page.locator('label[for="start"]').count() == 1
        page.screenshot(path=str(output / "planner-desktop.png"), full_page=True)
        page.get_by_role("button", name="Swap start and finish locations").click()
        assert page.locator("#start").input_value() == "Demo Destination, TX"
        assert page.locator("#finish").input_value() == "Demo Origin, TX"
        checks.append("Swap preserves the exact input strings")
        page.locator("#initial-price").fill("")
        page.get_by_role("button", name="Find fuel stops").click()
        page.wait_for_function("document.getElementById('status').className === 'error'")
        assert "sample-request" in page.locator("#status").inner_text()
        assert page.locator("#submit").is_enabled()
        captured = page.evaluate("window.__requests")
        assert len(captured) == 1
        assert "initial_fuel_price_usd_per_gallon" not in captured[0]
        assert captured[0]["corridor_miles"] == 3 and captured[0]["max_corridor_miles"] == 10
        checks.append("Correct payload, optional-price omission, backend error and request ID, retry enabled")
        page.locator(".advanced summary").click()
        page.locator("#max-corridor").fill("2")
        page.get_by_role("button", name="Find fuel stops").click()
        assert "Maximum corridor" in page.locator("#status").inner_text()
        assert page.evaluate("window.__requests.length") == 1
        checks.append("Invalid corridor order rejected without an API request")
        page.locator("#max-corridor").fill("10")
        page.evaluate("window.__mode = 'redirect'")
        page.get_by_role("button", name="Find fuel stops").click()
        page.wait_for_function("document.getElementById('status').textContent.includes('invalid saved-map link')")
        assert page.url == "about:blank"
        checks.append("Cross-origin saved-map URL rejected")
        page.evaluate("window.__mode = 'html'")
        page.get_by_role("button", name="Find fuel stops").click()
        page.wait_for_function("document.getElementById('status').textContent.includes('unreadable response')")
        checks.append("Non-JSON server response handled without JavaScript error")
        page.set_viewport_size({"width": 390, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")
        page.screenshot(path=str(output / "planner-mobile.png"), full_page=True)
        checks.append("Mobile 390px form, native controls and no page overflow")
        assert not errors, errors
        browser.close()
    report = {"status": "passed", "checks": checks, "javascript_errors": errors,
              "scope": "Production form JS/CSS with static template expansion and an explicitly stubbed fetch function (no HTTP)",
              "django_template_engine_executed": False, "drf_http_executed": False}
    (output / "form-report.json").write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--preview", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--executable-path")
    args = parser.parse_args()
    run(args.preview, args.output, args.executable_path)
