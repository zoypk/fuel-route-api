"""Offline synthetic CPU benchmark. Does not benchmark provider or Django HTTP latency."""
from decimal import Decimal
import json
from pathlib import Path
import platform
import random
import statistics
import sys
import time
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from planner.domain.optimizer import optimize_fuel  # noqa: E402
from planner.domain.types import Offer, Station  # noqa: E402


def main():
    randomizer = random.Random(77)
    rows = []
    for count in (100, 1000, 6626, 20000):
        offers = [Offer(Station(str(i), "Synthetic", "", "", "TX", Decimal(randomizer.randint(2000, 6000))/1000,
                                36, -100, "synthetic-benchmark-only"), Decimal(i)*Decimal(3000)/count)
                  for i in range(count)]
        timings = []
        for _ in range(15):
            started = time.perf_counter()
            plan = optimize_fuel(Decimal(3000), offers)
            timings.append((time.perf_counter()-started)*1000)
        rows.append({"candidate_stations": count, "median_ms": round(statistics.median(timings), 3),
                     "min_ms": round(min(timings), 3), "purchases": len(plan.purchases)})
    print(json.dumps({"python": platform.python_version(), "workload": "synthetic 3000-mile fixed-route optimizer only",
                      "timing_excludes": "Django, database, HTTP, geocoding, route geometry and browser map tiles", "results": rows}, indent=2))

if __name__ == "__main__": main()
