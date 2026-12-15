"""One explicit submission gate: real framework, browser, data, and live routes.

--live authorizes public routing/browser calls. --download allows geography
downloads. Station enrichment requires --enrich.
A framework-only pass is never reported as submission-ready.
"""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

LIVE_CASES = [
    ("west", "Los Angeles, CA", "Oklahoma City, OK", 2),
    ("midwest", "New York, NY", "Chicago, IL", 1),
    ("north", "Seattle, WA", "Denver, CO", 2),
    ("southeast", "Miami, FL", "Atlanta, GA", 1),
    ("central", "Dallas, TX", "Minneapolis, MN", 1),
    ("east", "Boston, MA", "Richmond, VA", 1),
    ("zero", "Los Angeles, CA", "San Diego, CA", 0),
    ("fallback", "Los Angeles, CA", "Portland, OR", 1),
]
BROWSER_CASES = [("west", "live-browser"), ("midwest", "live-browser-midwest"),
                 ("zero", "live-browser-zero"), ("fallback", "live-browser-fallback")]


def release_ready(steps: list[dict], *, live_requested: bool) -> bool:
    """Do not promote a subset of successful checks into a full release pass."""
    required = {"lint", "framework", "framework-browser", "real-data", "real-startup"}
    required.update(f"live-{label}" for label, *_ in LIVE_CASES)
    required.update(name for _, name in BROWSER_CASES)
    outcomes = {step["name"]: step["status"] for step in steps}
    return live_requested and required <= outcomes.keys() and all(outcomes[k] == "passed" for k in required)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--download", action="store_true")
    parser.add_argument("--enrich", action="store_true", help="Refresh from OSM extracts during data preparation.")
    parser.add_argument("--reviewed-coordinates", type=Path)
    parser.add_argument("--min-coverage", type=float, default=0,
                        help="Optional additional percentage floor. Each priced state must have a located station.")
    parser.add_argument("--browser-executable")
    parser.add_argument("--output", type=Path, default=ROOT / "var/submission-gate")
    args = parser.parse_args()
    if (args.download or args.enrich) and not args.live:
        parser.error("--download and --enrich require --live")
    if not 0 <= args.min_coverage <= 100:
        parser.error("Coverage must be between 0 and 100 percent")
    # Fresh run directories prevent evidence from earlier revisions being reused.
    output = args.output.resolve() / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")
    output.mkdir(parents=True)
    report = {"status": "running", "submission_ready": False, "steps": [],
              "created_at": datetime.now(timezone.utc).isoformat(), "live_requested": args.live,
              "coverage_policy_percent": args.min_coverage, "output": str(output)}
    reference_data = Path(os.environ.get("DATA_DIR", ROOT / "var")).resolve()
    runtime = TemporaryDirectory(prefix="fuel-route-acceptance-")
    real_runtime = Path(runtime.name) / "real"
    env = {**os.environ, "DJANGO_SETTINGS_MODULE": "config.settings", "DJANGO_DEBUG": "true",
           "DJANGO_ALLOWED_HOSTS": "127.0.0.1", "DATA_DIR": str(real_runtime),
           "BOUNDARY_FILE": str(real_runtime / "us-states.geojson")}

    def save():
        report["submission_ready"] = release_ready(report["steps"], live_requested=args.live)
        (output / "acceptance.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    def step(name, command, *, required_success=True):
        started = time.perf_counter()
        with (output / f"{name}.log").open("w", encoding="utf-8") as handle:
            try:
                completed = subprocess.run(command, cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT)
                code = completed.returncode
            except OSError as exc:
                handle.write(str(exc) + "\n")
                code = 127
        report["steps"].append({"name": name, "status": "passed" if code == 0 else "failed",
                                "command": command, "exit_code": code,
                                "elapsed_seconds": round(time.perf_counter() - started, 3), "log": f"{name}.log"})
        save()
        if code and required_success:
            raise RuntimeError(f"{name} failed; inspect {output / (name + '.log')}")
        return code == 0

    server = None
    try:
        step("lint", [sys.executable, "-m", "ruff", "check", "."])
        step("framework", [sys.executable, "scripts/check.py", "--output", str(output / "framework")])
        command = [sys.executable, "scripts/demo.py", "--smoke", "--browser", "--port", "0",
                   "--router-port", "0", "--evidence-dir", str(output / "framework-browser"),
                   "--runtime-dir", str(Path(runtime.name) / "demo")]
        if args.browser_executable:
            command += ["--browser-executable", args.browser_executable]
        step("framework-browser", command)
        if not args.live:
            report.update(status="framework_only_passed", note="Real data, live routes and live tiles were not requested; not submission-ready.")
        else:
            command = [sys.executable, "scripts/prepare_submission_data.py", "--output", str(output / "data"),
                       "--min-coverage", str(args.min_coverage),
                       "--geography-cache", str(reference_data / "downloads")]
            if args.download:
                command += ["--download"]
            if args.enrich:
                command += ["--enrich", "--osm-dir", str(reference_data / "osm")]
            if args.reviewed_coordinates:
                command += ["--reviewed-coordinates", str(args.reviewed_coordinates.resolve())]
            if not step("real-data", command, required_success=False):
                coverage = output / "data/coverage.json"
                if not coverage.is_file() or json.loads(coverage.read_text(encoding="utf-8"))["invalid_coordinate_ids"]:
                    raise RuntimeError("Real data could not be prepared. See data/preparation.json.")
            from scripts.demo import free_port, wait_ready
            port = free_port(0)
            base = f"http://127.0.0.1:{port}"
            provider = env.get("OSRM_BASE_URL", "https://router.project-osrm.org")
            if urlsplit(provider).hostname in {None, "localhost", "127.0.0.1", "::1"}:
                raise RuntimeError("The submission gate requires a non-loopback OSRM provider.")
            with (output / "real-server.log").open("w", encoding="utf-8") as handle:
                server = subprocess.Popen([sys.executable, "manage.py", "runserver", f"127.0.0.1:{port}", "--noreload"],
                                          cwd=ROOT, env=env, stdout=handle, stderr=subprocess.STDOUT)
                wait_ready(base + "/ready/", [server])
                report["configured_router"] = provider
                report["steps"].append({"name": "real-startup", "status": "passed", "base": base})
                save()
                route_outcomes = {}
                for label, start, finish, stops in LIVE_CASES:
                    command = [sys.executable, "scripts/live_smoke.py", "--base-url", base,
                               "--start", start, "--finish", finish, "--min-stops", str(stops),
                               "--output", str(output / ("live-" + label)), "--require-cold"]
                    if stops == 0:
                        command.append("--expect-zero-stops")
                    if label == "fallback":
                        command.append("--expect-estimated")
                    elif label == "west":
                        command.append("--expect-csv-only")
                    route_outcomes[label] = step("live-" + label, command, required_success=False)
                for label, name in BROWSER_CASES:
                    if route_outcomes[label]:
                        command = [sys.executable, "scripts/live_browser.py",
                                   "--evidence", str(output / ("live-" + label)), "--output", str(output / name)]
                        if args.browser_executable:
                            command += ["--executable-path", args.browser_executable]
                        step(name, command, required_success=False)
                    else:
                        report["steps"].append({"name": name, "status": "blocked", "reason": f"live-{label} failed"})
            report["status"] = "passed" if release_ready(report["steps"], live_requested=True) else "failed"
    except Exception as exc:
        report.update(status="failed", error=str(exc))
    finally:
        if server is not None:
            server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
        save()
        runtime.cleanup()
    print(json.dumps(report, indent=2))
    return 0 if report["status"] in {"passed", "framework_only_passed"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
