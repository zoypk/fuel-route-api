import pytest
from scripts.submission_gate import release_ready

NAMES = ["lint", "framework", "framework-browser", "real-data", "real-startup",
         "live-west", "live-midwest", "live-north", "live-southeast", "live-central",
         "live-east", "live-zero", "live-fallback", "live-browser", "live-browser-midwest",
         "live-browser-zero", "live-browser-fallback"]


def steps():
    return [{"name": name, "status": "passed"} for name in NAMES]


def test_all_required_checks_and_live_intent_are_required():
    assert release_ready(steps(), live_requested=True)
    assert not release_ready(steps(), live_requested=False)


@pytest.mark.parametrize("name", NAMES)
def test_any_missing_required_check_prevents_signoff(name):
    assert not release_ready([s for s in steps() if s["name"] != name], live_requested=True)


@pytest.mark.parametrize("status", ["failed", "blocked", "not_run", "running"])
@pytest.mark.parametrize("name", NAMES)
def test_any_nonpassing_required_check_prevents_signoff(name, status):
    actual = steps()
    next(s for s in actual if s["name"] == name)["status"] = status
    assert not release_ready(actual, live_requested=True)


def test_later_failed_check_cannot_hide_behind_earlier_pass():
    assert not release_ready(steps() + [{"name": "live-browser", "status": "failed"}], live_requested=True)
