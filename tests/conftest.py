"""Shared test setup."""

import os
import tempfile

import pytest

# Keep the tests away from the real cache and browser profile.
os.environ["TRN_DATA_DIR"] = tempfile.mkdtemp(prefix="trn-tests-")

from scraper import trn, vrfkit


@pytest.fixture(autouse=True)
def no_requests_to_tracker(monkeypatch):
    """Fail any test that would reach tracker.gg, even when the error is caught on the way."""
    tried: list[str] = []

    async def refuse(self, url):
        tried.append(url)
        raise AssertionError(f"A test tried to fetch {url}")

    for backend in (trn.PlaywrightBackend, trn.FlareSolverrBackend):
        monkeypatch.setattr(backend, "fetch", refuse)
    yield
    assert not tried, f"Tests must not reach tracker.gg, but this one asked for {tried}"


@pytest.fixture(autouse=True)
def only_the_vrfkit_a_test_sets(monkeypatch):
    """Keep a vrfkit built or installed for real use out of the tests."""
    monkeypatch.setattr(vrfkit, "find", lambda setting, project: setting)
