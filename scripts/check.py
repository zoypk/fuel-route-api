"""Run the framework and native-cache checks using the current interpreter."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "var/test-evidence")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    with TemporaryDirectory(prefix="fuel-route-check-") as runtime:
        commands = [
            ["-m", "compileall", "-q", "config", "planner", "scripts", "tests"],
            ["-m", "pytest", "tests/core", "-q"],
            ["scripts/review_samples.py", "--output", str(output / "sample-results-native.json")],
            ["manage.py", "check"],
            ["manage.py", "makemigrations", "--check", "--dry-run"],
            ["manage.py", "test", "tests.integration", "-v", "2"],
            ["scripts/demo.py", "--smoke", "--port", "0", "--router-port", "0",
             "--evidence-dir", str(output / "framework-demo"), "--runtime-dir", runtime],
        ]
        for command in commands:
            result = subprocess.run([sys.executable, *command], cwd=ROOT)
            if result.returncode:
                return result.returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
