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
from datetime import datetime, timedelta, timezone

WORKFLOW = "build.yml"
#: The primary schedule fires at 00:30 UTC and takes about 25 minutes. Twenty
#: hours leaves room for a delayed run to still count, while a run that
#: finished yesterday afternoon cannot.
MAX_AGE = timedelta(hours=20)
ACTIVE = {"queued", "in_progress", "requested", "waiting", "pending"}


def gh(*args: str) -> str:
    return subprocess.run(
        ["gh", *args], capture_output=True, text=True, check=True
    ).stdout


def main() -> int:
    force = (os.environ.get("FORCE") or "").strip().lower() == "true"
    runs = json.loads(
        gh(
            "run",
            "list",
            "--workflow",
            WORKFLOW,
            "--limit",
            "20",
            "--json",
            "status,conclusion,createdAt",
        )
    )

    active = next((r for r in runs if r.get("status") in ACTIVE), None)
    if active:
        print(f"a build is already {active['status']}; not dispatching another")
        return 0

    successes = [r for r in runs if r.get("conclusion") == "success" and r.get("createdAt")]
    if successes and not force:
        created = datetime.fromisoformat(successes[0]["createdAt"].replace("Z", "+00:00"))
        age = datetime.now(timezone.utc) - created
        print(f"the last successful build was {age.total_seconds() / 3600:.1f} h ago")
        if age < MAX_AGE:
            print("today's build exists; nothing to dispatch")
            return 0

    gh("workflow", "run", WORKFLOW, "--ref", "main")
    print(f"dispatched {WORKFLOW} on main")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
