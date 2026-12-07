"""The watchdog uses the data ref, both public hosts and the Actions API offline."""

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from pipeline.clock import FrozenClock
from pipeline.config import load_config
from pipeline.watchdog import Watchdog, WatchdogError

KEY = "2026-12-04-daily"
EDITION = (Path(__file__).resolve().parents[1] / "fixtures/editions" / f"{KEY}.json").read_bytes()
CONFIG = load_config()


class Services:
    def __init__(self) -> None:
        self.staged = False
        self.main = False
        self.mirror = False
        self.edition = EDITION
        self.runs: list[dict[str, str]] = []
        self.dispatches: list[dict[str, Any]] = []
        self.hosts: set[str] = set()
        self.clock = FrozenClock(datetime(2026, 12, 4, 2, 15, tzinfo=UTC))
        self.after_sleep: Callable[[], None] = lambda: None

    def sleep(self, seconds: float) -> None:
        self.clock.advance(timedelta(seconds=seconds))
        self.after_sleep()

    def check(self, *, post_release: bool = False) -> str:
        with httpx.Client(transport=httpx.MockTransport(self.request)) as client:
            return Watchdog(client, "mock-token", CONFIG, self.clock, self.sleep).check(
                post_release=post_release
            )

    def request(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.url.host == "api.github.com":
            if path.endswith("/git/ref/heads/data"):
                return httpx.Response(200, json={"object": {"sha": "a" * 40}})
            if path.endswith("/runs"):
                return httpx.Response(200, json={"workflow_runs": self.runs})
            if path.endswith("/dispatches"):
                payload = json.loads(request.content)
                self.dispatches.append(payload["inputs"])
                return httpx.Response(204)
            assert request.url.params["ref"] == "a" * 40
            served = self.staged
        else:
            assert "authorization" not in request.headers
            assert request.url.host is not None
            self.hosts.add(request.url.host)
            served = self.main if request.url.host.endswith("pages.dev") else self.mirror
        if path.endswith("/index.json"):
            entries = [
                {
                    "key": KEY,
                    "path": f"editions/{KEY}.json",
                    "kind": "daily",
                    "release_at": "2026-12-04T08:00:00+05:30",
                    "printed": 2,
                }
            ]
            return httpx.Response(
                200, json={"schema_version": 1, "editions": entries if served else []}
            )
        assert path.endswith(f"/editions/{KEY}.json")
        return httpx.Response(200, content=self.edition if "contents" in path else EDITION)


def test_watchdog_accepts_valid_edition_on_both_hosts() -> None:
    services = Services()
    services.staged = services.main = services.mirror = True
    assert "both hosts" in services.check()
    assert not services.dispatches


def test_watchdog_waits_for_build_and_checks_again() -> None:
    services = Services()
    services.runs = [{"status": "queued", "display_title": "build"}]

    def finish_build() -> None:
        services.staged = services.main = services.mirror = True

    services.after_sleep = finish_build
    assert "both hosts" in services.check()
    assert not services.dispatches


def test_watchdog_stops_waiting_at_release_without_duplicating_an_active_build() -> None:
    services = Services()
    services.runs = [{"status": "in_progress", "display_title": "build"}]
    assert "still queued or running" in services.check()
    assert services.clock.now() == datetime(2026, 12, 4, 2, 30, tzinfo=UTC)
    services.clock.advance(timedelta(minutes=15))
    with pytest.raises(WatchdogError, match="still queued or running"):
        services.check(post_release=True)
    assert not services.dispatches


@pytest.mark.parametrize("staged", [False, True], ids=["rebuild", "redeploy"])
def test_watchdog_dispatches_each_kind_once(staged: bool) -> None:
    services = Services()
    services.staged = staged
    services.main = True
    kind = "redeploy" if staged else "build"
    assert f"dispatched {kind}" in services.check()
    assert services.dispatches == [
        {
            "edition": KEY,
            "dry_run": "false",
            "timer": "true",
            "watchdog": "true",
            **({"redeploy": "true"} if staged else {}),
        }
    ]
    services.runs = [{"status": "completed", "display_title": f"Watchdog {kind} {KEY}"}]
    assert "already dispatched" in services.check()
    assert len(services.dispatches) == 1


def test_watchdog_fails_post_release_even_after_asking_for_repair() -> None:
    services = Services()
    services.clock.advance(timedelta(minutes=30))
    with pytest.raises(WatchdogError, match=r"main and mirror.*dispatched build"):
        services.check(post_release=True)
    assert services.hosts == {"since-when.pages.dev", "t-rexbytes.github.io"}


@pytest.mark.parametrize("invalid", [True, False], ids=["invalid-file", "different-hash"])
def test_watchdog_checks_edition_file_and_host_hashes(invalid: bool) -> None:
    services = Services()
    services.staged = services.main = services.mirror = True
    services.edition = b"{}" if invalid else EDITION + b"\n"
    assert ("dispatched build" if invalid else "dispatched redeploy") in services.check()
