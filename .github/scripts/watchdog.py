"""Dispatch the daily build when GitHub's scheduler did not.

The `build` workflow is registered for 00:30 UTC. GitHub documents that
scheduled runs may be delayed, and that they can be dropped entirely; on
2026-12-14 the 00:30 run was never created. A daily rebuild that silently
stops happening is the one failure this repository cannot detect from inside
itself, so a second, independent schedule checks whether the day's build
exists and asks for one when it does not.

This is a safety net, not a second pipeline. It dispatches the real `build`
workflow, which owns every guard, and it does nothing when a build is already
running or one finished within the last 20 hours.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

WORKFLOW = "build.yml"
BRANCH = "main"
#: The primary schedule fires at 00:30 UTC and takes about 25 minutes. Twenty
#: hours leaves room for a delayed run to still count, while a run that
#: finished yesterday afternoon cannot.
MAX_AGE = timedelta(hours=20)
ACTIVE = {"queued", "in_progress", "requested", "waiting", "pending"}
NON_FULL_TAGS = ("[dry-run]", "[partial]")
GH_ATTEMPTS = 3
GH_BACKOFF_SECONDS = 10


def gh(
    *args: str,
    attempts: int = GH_ATTEMPTS,
    backoff_seconds: float = GH_BACKOFF_SECONDS,
    sleep: Callable[[float], None] | None = None,
) -> str:
    sleeper = time.sleep if sleep is None else sleep
    for attempt in range(1, attempts + 1):
        try:
            return subprocess.run(
                ["gh", *args], capture_output=True, text=True, check=True
            ).stdout
        except subprocess.CalledProcessError as exc:
            if attempt >= attempts:
                raise
            delay = attempt * backoff_seconds
            print(
                f"::warning::gh {' '.join(args[:2])} failed "
                f"(attempt {attempt} of {attempts}, exit {exc.returncode}); "
                f"retrying in {delay}s",
                file=sys.stderr,
            )
            sleeper(delay)
    raise AssertionError("unreachable")


def is_full_main_run(run: dict) -> bool:
    if run.get("headBranch") != BRANCH:
        return False
    if run.get("event") == "schedule":
        return True
    title = run.get("displayTitle") or ""
    return not any(tag in title for tag in NON_FULL_TAGS)


def main(now: Callable[[], datetime] | None = None) -> int:
    clock = (lambda: datetime.now(timezone.utc)) if now is None else now
    force = (os.environ.get("FORCE") or "").strip().lower() == "true"
    raw_runs = json.loads(
        gh(
            "run",
            "list",
            "--workflow",
            WORKFLOW,
            "--branch",
            BRANCH,
            "--limit",
            "20",
            "--json",
            "status,conclusion,createdAt,headBranch,event,displayTitle",
        )
    )
    runs = [r for r in raw_runs if is_full_main_run(r)]

    active = next((r for r in runs if r.get("status") in ACTIVE), None)
    if active:
        print(f"a build is already {active['status']}; not dispatching another")
        return 0

    successes = [r for r in runs if r.get("conclusion") == "success" and r.get("createdAt")]
    if successes and not force:
        created = datetime.fromisoformat(successes[0]["createdAt"].replace("Z", "+00:00"))
        age = clock() - created
        print(f"the last successful build was {age.total_seconds() / 3600:.1f} h ago")
        if age < MAX_AGE:
            print("today's build exists; nothing to dispatch")
            return 0

    gh("workflow", "run", WORKFLOW, "--ref", BRANCH)
    print(f"dispatched {WORKFLOW} on {BRANCH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
