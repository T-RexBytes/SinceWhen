"""Watchdog: pre- and post-release health checks (docs/blocks/watchdog.md)."""

from __future__ import annotations

import argparse
import os
import re
import sys
from collections.abc import Callable
from datetime import timedelta
from hashlib import sha256
from time import sleep

import httpx
from pydantic import ValidationError

from pipeline.clock import Clock, EditionWindow, SystemClock, edition_key_at, edition_window
from pipeline.config import SECTION_ORDER, Config, load_config
from pipeline.schemas import ArchiveIndex, Edition

API = "https://api.github.com/repos/T-RexBytes/SinceWhen"
BUILD = "/actions/workflows/build.yml"
HOSTS = {
    "main": "https://since-when.pages.dev/data",
    "mirror": "https://t-rexbytes.github.io/SinceWhen/data",
}


class WatchdogError(RuntimeError):
    """A health check or repair request failed."""


class Watchdog:
    def __init__(
        self,
        client: httpx.Client,
        token: str,
        config: Config,
        clock: Clock,
        wait: Callable[[float], None],
    ) -> None:
        self.client = client
        self.token = token
        self.config = config
        self.clock = clock
        self.wait = wait

    def _api(
        self,
        path: str,
        *,
        params: dict[str, str | int] | None = None,
        inputs: dict[str, str] | None = None,
    ) -> httpx.Response:
        raw = path.startswith("/contents/")
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
        }
        try:
            response = self.client.request(
                "GET" if inputs is None else "POST",
                API + path,
                params=params,
                headers=headers,
                json=None if inputs is None else {"ref": "main", "inputs": inputs},
            )
        except httpx.RequestError:
            raise WatchdogError(f"GitHub request failed for {path}") from None
        if not response.is_success and not (raw and response.status_code == 404):
            raise WatchdogError(f"GitHub returned HTTP {response.status_code} for {path}")
        return response

    def _edition_hash(self, window: EditionWindow, read: Callable[[str], bytes]) -> bytes | None:
        try:
            index = ArchiveIndex.model_validate_json(read("index.json"))
            entry = next((entry for entry in index.editions if entry.key == window.key), None)
            if entry is None or entry.release_at != window.release_at or entry.printed < 1:
                return None
            raw = read(entry.path)
            if len(raw) > self.config.stores.edition_max_bytes:
                return None
            edition = Edition.model_validate_json(raw)
        except ValidationError:
            return None
        printed = len(edition.trending) + sum(
            len(edition.sections.get(section)) for section in SECTION_ORDER
        )
        if (
            edition.key != window.key
            or edition.release_at != window.release_at
            or edition.stats.printed != entry.printed
            or printed != entry.printed
        ):
            return None
        return sha256(raw).digest()

    def _staged_hash(self, window: EditionWindow) -> bytes | None:
        # Pin both reads to the same commit, even if a build pushes between them.
        ref = self._api("/git/ref/heads/data").json().get("object", {}).get("sha")
        if not isinstance(ref, str) or not re.fullmatch(r"[0-9a-f]{40}", ref):
            raise WatchdogError("GitHub did not return the data branch commit")

        def read(path: str) -> bytes:
            response = self._api(f"/contents/archive/{path}", params={"ref": ref})
            return response.content if response.is_success else b""

        return self._edition_hash(window, read)

    def _host_hash(self, base: str, window: EditionWindow) -> bytes | None:
        checked_at = self.clock.now().isoformat()

        def read(path: str) -> bytes:
            try:
                response = self.client.get(
                    f"{base}/{path}",
                    params={"watchdog": checked_at},
                    headers={"Cache-Control": "no-cache"},
                )
                return response.content if response.is_success else b""
            except httpx.RequestError:
                return b""

        return self._edition_hash(window, read)

    def _build_state(self, window: EditionWindow, kind: str) -> tuple[bool, bool]:
        title = f"Watchdog {kind} {window.key}"
        # Include a day of overlap for runs queued before midnight IST.
        since = min(window.date, self.clock.now().date()) - timedelta(days=1)
        params: dict[str, str | int] = {
            "branch": "main",
            "created": f">={since}",
            "per_page": 100,
            "page": 1,
        }
        active = attempted = False
        for page in range(1, 11):
            params["page"] = page
            response = self._api(f"{BUILD}/runs", params=params)
            result = response.json()
            runs = result.get("workflow_runs")
            if not isinstance(runs, list):
                raise WatchdogError("GitHub did not return the build runs")
            for run in runs:
                active |= run["status"] != "completed"
                attempted |= run["display_title"] == title
            if active and attempted:
                return active, attempted
            if "next" not in response.links:
                if result.get("total_count", 0) > 1000:
                    break
                return active, attempted
        raise WatchdogError("GitHub build history is too large to check for earlier repairs")

    def check(self, key: str | None = None, *, post_release: bool = False) -> str:
        window = edition_window(key or edition_key_at(self.clock.now()), self.config.schedule)
        if post_release and self.clock.now() < window.release:
            raise WatchdogError(f"{window.key} is not due for release yet")
        while True:
            staged = self._staged_hash(window)
            missing = []
            for host, base in HOSTS.items():
                served = self._host_hash(base, window)
                if served is None or (staged is not None and staged != served):
                    missing.append(host)
            if staged is not None and not missing:
                return f"{window.key}: valid edition on data and both hosts"

            kind = "build" if staged is None else "redeploy"
            active, attempted = self._build_state(window, kind)
            remaining = (window.release - self.clock.now()).total_seconds()
            if active and not post_release and remaining > 0:
                self.wait(min(60, remaining))
                continue
            if active:
                action = "a build is still queued or running"
            elif attempted:
                action = f"watchdog already dispatched {kind}"
            else:
                inputs = {
                    "edition": window.key,
                    "dry_run": "false",
                    "timer": "true",
                    "watchdog": "true",
                }
                if kind == "redeploy":
                    inputs["redeploy"] = "true"
                self._api(f"{BUILD}/dispatches", inputs=inputs)
                action = f"watchdog dispatched {kind}"
            problems = [] if staged is not None else ["no valid edition staged on data"]
            if missing:
                problems.append(f"edition missing or different on {' and '.join(missing)}")
            message = f"{window.key}: {', '.join(problems)} ({action})"
            if post_release:
                raise WatchdogError(message)
            return message


def add_parser(commands: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    parser = commands.add_parser(
        "watchdog", help="check the edition and request a repair if needed"
    )
    parser.add_argument("--edition", metavar="KEY")
    parser.add_argument("--post-release", action="store_true")


def run_cli(args: argparse.Namespace) -> int:
    token = os.environ.get("GITHUB_TOKEN")
    if not token:
        print("Watchdog: GITHUB_TOKEN is required", file=sys.stderr)
        return 2
    with httpx.Client(timeout=10) as client:
        try:
            print(
                Watchdog(client, token, load_config(), SystemClock(), sleep).check(
                    args.edition, post_release=args.post_release
                )
            )
        except WatchdogError as exc:
            print(f"Watchdog: {exc}", file=sys.stderr)
            return 1
        except (ValueError, KeyError, TypeError, AttributeError):
            print(
                "Watchdog: invalid edition key, configuration or GitHub response", file=sys.stderr
            )
            return 2
    return 0
