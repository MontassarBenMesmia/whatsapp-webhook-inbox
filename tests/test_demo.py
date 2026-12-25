import pytest
from fastapi.testclient import TestClient

from inbox.app import create_app
from inbox.demo import SCENARIOS
from inbox.settings import Settings

from .conftest import BASE_URL, SECRET


@pytest.fixture(scope="module")
def demo():
    with TestClient(create_app(Settings(BASE_URL, SECRET, demo_mode=True))) as c:
        yield c


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_reaches_the_expected_result(demo, name):
    run = demo.post(f"/api/scenarios/{name}").json()
    assert run["result"] == run["expected"]


def test_id_only_approach_is_wrong_when_updates_share_an_id(demo):
    assert demo.post("/api/scenarios/in-order").json()["id_only"] == "sent"


def test_crash_is_rolled_back_then_applied(demo):
    steps = demo.post("/api/scenarios/crash").json()["steps"]
    assert [s["outcome"] for s in steps] == ["applied", "rolled_back", "applied"]


def test_unknown_scenario_is_404(demo):
    assert demo.post("/api/scenarios/nope").status_code == 404
