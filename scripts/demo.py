"""Run the real Django/DRF application against an isolated synthetic HTTP router.

After dependencies are installed, no network outside localhost is required.
Use --smoke for an automated run that writes evidence and terminates both servers.
The default keeps the demo open until Ctrl+C. Never modifies the real-data database.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import importlib.util
import json
import os
from pathlib import Path
import socket
import statistics
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def free_port(port):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", port))
        return sock.getsockname()[1]


def wait_ready(url, processes):
    import httpx
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if any(p.poll() is not None for p in processes):
            raise RuntimeError("Demo child process exited; inspect the evidence logs.")
        try:
            if httpx.get(url, timeout=1, trust_env=False).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.1)
    raise RuntimeError(f"Startup check did not succeed: {url}")


def verify(base, router_url, output):
    import httpx
    from planner.demo.fixture import REQUEST
    from scripts.acceptance_ledger import validate_result
    times = []
    with httpx.Client(base_url=base, timeout=30, trust_env=False) as client:
        ready = client.get("/ready/")
        ready.raise_for_status()
        assert ready.json()["data_mode"] == "synthetic-demo"
        # Cold concurrency checks same-key coalescing via real Django file cache.
        def post_one(_):
            start = time.perf_counter()
            response = client.post("/api/v1/routes/", json=REQUEST)
            response.raise_for_status()
            return response.json(), (time.perf_counter()-start)*1000
        with ThreadPoolExecutor(max_workers=4) as executor:
            concurrent = list(executor.map(post_one, range(4)))
        calls = httpx.get(router_url+"/metrics/", trust_env=False).json()["route_calls"]
        assert calls == 2, f"Expected coalesced base+stops lookups, saw {calls}"
        first = concurrent[0][0]
        for data, elapsed in concurrent:
            assert data["fuel"]["total_money_spent_usd"] == "140.00"
            assert data["fuel"]["total_fuel_consumption_cost_usd"] == "315.00"
            assert data["demonstration"]["mode"] == "synthetic"
            assert len(data["fuel_stops"]) == 2
            validate_result(data, expected_request=REQUEST, min_stops=2, allow_synthetic=True)
            assert data["metrics"]["routing_network_calls"] <= 2
        for _ in range(10):
            data, elapsed = post_one(None)
            assert data["metrics"]["routing_network_calls"] == 0
            times.append(elapsed)
        assert client.get(first["result_url"]).json()["fuel"] == first["fuel"]
        page = client.get(first["map_url"])
        page.raise_for_status()
        assert "plan-data" in page.text
        assert client.post("/api/v1/routes/", json={}).status_code == 400
        zero = client.post("/api/v1/routes/", json={**REQUEST, "finish": REQUEST["start"]})
        zero.raise_for_status()
        assert zero.json()["metrics"]["routing_network_calls"] == 0
        assert zero.json()["fuel"]["total_money_spent_usd"] == "0.00"
        (output / "api-result.json").write_text(json.dumps(first, indent=2)+"\n")
        (output / "saved-map.html").write_text(page.text, encoding="utf-8")
        report = {"status": "passed", "mode": "real Django/DRF over localhost; SYNTHETIC routing/data",
                  "framework_executed": True, "live_public_routing": False,
                  "concurrent_cold_requests": 4, "total_upstream_http_calls": calls,
                  "cold_concurrent_http_ms": [round(t, 3) for _, t in concurrent],
                  "warm_requests": len(times), "warm_http_median_ms": round(statistics.median(times), 3),
                  "warm_http_p95_ms": round(sorted(times)[-1], 3),
                  "p95_method": "nearest-rank; n=10, therefore maximum",
                  "warm_upstream_calls": 0, "map_url": base + first["map_url"],
                  "browser_rendering_verified": False}
        (output / "demo-report.json").write_text(json.dumps(report, indent=2)+"\n")
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--browser", action="store_true", help="Require the actual Django/DRF browser flow to pass.")
    parser.add_argument("--browser-executable", help="Optional local Chromium path.")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--router-port", type=int, default=8999)
    parser.add_argument("--evidence-dir", type=Path, default=ROOT / "var-demo/evidence")
    parser.add_argument("--runtime-dir", type=Path, default=ROOT / "var-demo",
                        help="Isolated synthetic database and cache directory.")
    args = parser.parse_args()
    args.evidence_dir = args.evidence_dir.resolve()
    args.evidence_dir.mkdir(parents=True, exist_ok=True)
    missing = [p for p in ("django", "rest_framework", "whitenoise", "httpx") if importlib.util.find_spec(p) is None]
    if missing:
        report = {"status": "blocked", "framework_executed": False, "missing_dependencies": missing,
                  "remedy": "python -m pip install -r requirements-dev.txt"}
        (args.evidence_dir / "demo-report.json").write_text(json.dumps(report, indent=2)+"\n")
        parser.exit(2, json.dumps(report)+"\n")
    port, router_port = free_port(args.port), free_port(args.router_port)
    if port == router_port:
        parser.error("Application and fixture router need distinct ports.")
    runtime = args.runtime_dir.resolve()
    if runtime == Path(os.environ.get("DATA_DIR", ROOT / "var")).resolve():
        parser.error("The synthetic runtime must be separate from the real data directory.")
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.demo_settings",
           "DEMO_ROUTER_PORT": str(router_port), "DEMO_DATA_DIR": str(runtime),
           "DJANGO_DEBUG": "true"}
    children = []
    try:
        with (args.evidence_dir / "setup.log").open("w") as setup:
            for command in (["migrate", "--noinput"], ["seed_demo"], ["collectstatic", "--noinput"]):
                subprocess.run([sys.executable, "manage.py", *command], cwd=ROOT, env=env,
                               stdout=setup, stderr=subprocess.STDOUT, check=True)
        with (args.evidence_dir / "router.log").open("w") as route_log, (args.evidence_dir / "django.log").open("w") as app_log:
            children.append(subprocess.Popen([sys.executable, "-m", "planner.demo.server", "--port", str(router_port)],
                cwd=ROOT, env=env, stdout=route_log, stderr=subprocess.STDOUT))
            children.append(subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
                cwd=ROOT, env=env, stdout=app_log, stderr=subprocess.STDOUT))
            base, router_url = f"http://127.0.0.1:{port}", f"http://127.0.0.1:{router_port}"
            wait_ready(router_url+"/health/", children)
            wait_ready(base+"/ready/", children)
            report = verify(base, router_url, args.evidence_dir)
            if args.browser:
                command = [sys.executable, "scripts/framework_browser.py", "--base", base,
                           "--output", str(args.evidence_dir / "browser")]
                if args.browser_executable:
                    command.extend(["--executable-path", args.browser_executable])
                subprocess.run(command, cwd=ROOT, check=True)
                report["browser_rendering_verified"] = True
                (args.evidence_dir / "demo-report.json").write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report, indent=2), flush=True)
            if not args.smoke:
                print(f"SYNTHETIC demo: {base}/ — Ctrl+C stops both processes.", flush=True)
                while all(p.poll() is None for p in children):
                    time.sleep(1)
    except KeyboardInterrupt:
        pass
    except Exception as exc:
        (args.evidence_dir / "demo-report.json").write_text(json.dumps(
            {"status": "failed", "error": str(exc), "framework_acceptance_passed": False}, indent=2)+"\n")
        raise
    finally:
        for child in children:
            child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    main()
