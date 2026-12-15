"""Import the bundled real-data snapshot and export measured coordinate coverage."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true",
                        help="Allow downloads for geography and any opted-in enrichment.")
    parser.add_argument("--enrich", action="store_true", help="Explicitly refresh coordinates from OSM extracts.")
    parser.add_argument("--states", nargs="+", default=["all"], help="States to scan when enriching.")
    parser.add_argument("--geography-cache", type=Path,
                        default=Path(os.environ.get("DATA_DIR", ROOT / "var")) / "downloads")
    parser.add_argument("--osm-dir", type=Path, help="Location for explicitly requested OSM extracts.")
    parser.add_argument("--reviewed-coordinates", type=Path, help="Optional additional reviewed coordinate CSV.")
    parser.add_argument("--min-coverage", type=float, default=0,
                        help="Optional additional percentage floor. Each priced state must have a located station.")
    parser.add_argument("--output", type=Path, default=ROOT / "var/submission-data")
    args = parser.parse_args()
    args.output = args.output.resolve()
    args.output.mkdir(parents=True, exist_ok=True)
    if os.environ.get("DJANGO_SETTINGS_MODULE", "config.settings") != "config.settings":
        parser.error("Submission data must use config.settings, never demo/test settings.")
    if not 0 <= args.min_coverage <= 100:
        parser.error("Coverage must be between 0 and 100 percent.")
    steps = [["migrate", "--noinput"]]
    geo = ["bootstrap_geography"]
    cached = [(flag, args.geography_cache.resolve() / filename) for flag, filename in (
        ("--cities-zip", "cities500.zip"), ("--boundaries-zip", "us-states.zip"),
    )]
    if args.download or all(path.is_file() for _, path in cached):
        for flag, path in cached:
            if path.is_file():
                geo += [flag, str(path)]
        steps.append(geo)
    steps.append(["import_prices", str(ROOT / "data/fuel-prices-for-be-assessment.csv")])
    steps.append(["import_coordinates", str(ROOT / "data/assessment/coordinates.csv")])
    matched = ROOT / "data/assessment/matched-coordinates.csv"
    if matched.is_file():
        steps.append(["import_coordinates", str(matched)])
    if args.reviewed_coordinates:
        steps.append(["import_coordinates", str(args.reviewed_coordinates.resolve())])
    if args.enrich:
        enrichment = ["enrich_stations", "--states", *args.states,
                      "--report", str(args.output / "enrichment.json"),
                      "--unresolved", str(args.output / "unresolved.csv")]
        if args.download:
            enrichment.append("--download")
        if args.osm_dir:
            enrichment += ["--osm-dir", str(args.osm_dir.resolve())]
        steps.append(enrichment)
    steps.append(["export_coordinates", "--output", str(args.output),
                  "--min-coverage", str(args.min_coverage), "--enforce"])
    report = {"started_at": datetime.now(timezone.utc).isoformat(), "mode": "real-data", "steps": [], "status": "failed"}
    for index, step in enumerate(steps):
        log = args.output / f"{index + 1:02d}-{step[0]}.log"
        with log.open("w", encoding="utf-8") as handle:
            process = subprocess.run([sys.executable, "manage.py", *step], cwd=ROOT,
                                     stdout=handle, stderr=subprocess.STDOUT)
        report["steps"].append({"command": ["python", "manage.py", *step], "exit_code": process.returncode, "log": log.name})
        (args.output / "preparation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        if process.returncode:
            print(f"Data preparation did not pass; inspect {log}", file=sys.stderr)
            return process.returncode
    report["status"] = "passed"
    if args.enrich:
        enrichment_report = json.loads((args.output / "enrichment.json").read_text(encoding="utf-8"))
        if enrichment_report["status"] != "completed":
            report["status"] = "partial_enrichment"
    report["finished_at"] = datetime.now(timezone.utc).isoformat()
    (args.output / "preparation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
