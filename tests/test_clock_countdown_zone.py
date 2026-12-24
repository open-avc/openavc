"""A countdown reads its Target Time in the clock's Timezone.

The Target Time box writes a date and time with no zone of its own
(``2026-12-24T09:00``), and so does a script's ``isoformat()`` on a plain
datetime. With a Timezone chosen, that is the reading on that zone's clocks;
with none, on the panel's own, as it always was. A time that names its own
offset is that moment, whatever the clock's zone.

Run under Node against the panel's own module, on a panel in Los Angeles.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from tests import gates

CLOCK = Path(__file__).resolve().parents[1] / "openavc" / "web" / "panel" / "modules" / "clock.js"
NEW_YORK, BERLIN = "America/New_York", "Europe/Berlin"

# name: (the target as written, the clock's timezone, the moment it is)
TARGETS = {
    "a time in the clock's zone": ("2026-12-24T09:00", NEW_YORK, "2026-12-24T14:00:00Z"),
    "in summer time": ("2026-07-01T09:00", NEW_YORK, "2026-07-01T13:00:00Z"),
    "midnight": ("2026-12-25T00:00", NEW_YORK, "2026-12-25T05:00:00Z"),
    "a zone half an hour off": ("2026-12-24T09:00", "Asia/Kolkata", "2026-12-24T03:30:00Z"),
    "a zone fourteen hours ahead": ("2026-12-25T00:00", "Pacific/Kiritimati", "2026-12-24T10:00:00Z"),
    "with seconds, after a space": ("2026-12-24 09:00:30", NEW_YORK, "2026-12-24T14:00:30Z"),
    "with microseconds, as Python writes one": ("2026-12-24T09:00:00.000000", NEW_YORK, "2026-12-24T14:00:00Z"),
    "a date alone is its midnight": ("2026-12-24", "Asia/Tokyo", "2026-12-23T15:00:00Z"),
    "the last minute before the clocks go forward": ("2026-03-08T01:59", NEW_YORK, "2026-03-08T06:59:00Z"),
    "the first minute after": ("2026-03-08T03:00", NEW_YORK, "2026-03-08T07:00:00Z"),
    "an hour the clocks skip": ("2026-03-08T02:30", NEW_YORK, "2026-03-08T07:30:00Z"),
    "an hour the clocks skip, east of UTC": ("2026-03-29T02:30", BERLIN, "2026-03-29T01:30:00Z"),
    "an hour the clocks repeat is its first": ("2026-11-01T01:30", NEW_YORK, "2026-11-01T05:30:00Z"),
    "an hour the clocks repeat, east of UTC": ("2026-10-25T02:30", BERLIN, "2026-10-25T00:30:00Z"),
    "a time that says UTC": ("2026-12-24T09:00:00Z", NEW_YORK, "2026-12-24T09:00:00Z"),
    "a time that names an offset": ("2026-12-24T09:00:00+01:00", NEW_YORK, "2026-12-24T08:00:00Z"),
    "no timezone is the panel's own": ("2026-12-24T09:00", None, "2026-12-24T17:00:00Z"),
    "a timezone that is none is the panel's own": ("2026-12-24T09:00", "Mars/Base", "2026-12-24T17:00:00Z"),
}

_SCRIPT = """
const { ClockControl } = await import(process.argv[1]);
console.log(JSON.stringify(JSON.parse(process.argv[2]).map(({ element, held, now }) =>
    new ClockControl(element, () => held, { meetingStart: (id, at) => at }).text(new Date(now)))));
"""


def _drawn(clocks: list[dict]) -> list[str]:
    """What each countdown shows at its moment, on a panel in Los Angeles."""
    if shutil.which("node") is None:
        gates.skip_or_fail(gates.NODE, "node not installed")
    proc = subprocess.run(
        ["node", "--input-type=module", "-e", _SCRIPT, CLOCK.as_uri(), json.dumps(clocks)],
        capture_output=True, text=True, timeout=60, env={**os.environ, "TZ": "America/Los_Angeles"},
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


def _countdown(timezone: str | None, **target) -> dict:
    return {"id": "c", "type": "clock", "clock_mode": "countdown", "timezone": timezone, **target}


@pytest.mark.parametrize("where", ["the Target Time", "the state key"])
def test_a_target_is_the_moment_the_clocks_zone_reads_it(where: str) -> None:
    clocks = []
    for written, zone, moment in TARGETS.values():
        if where == "the Target Time":
            element, held = _countdown(zone, target_time=written), None
        else:
            element, held = _countdown(zone, bindings={"show": {"value": {"key": "var.end"}}}), written
        an_hour_before = moment.replace("Z", "+01:00")
        clocks.append({"element": element, "held": held, "now": an_hour_before})
    assert dict(zip(TARGETS, _drawn(clocks))) == {name: "1:00:00" for name in TARGETS}


def test_a_target_that_is_no_time_draws_none() -> None:
    clocks = [
        {"element": _countdown(NEW_YORK, target_time=written), "held": None, "now": "2026-12-24T13:00:00Z"}
        for written in ("soon", "2026-13-45T09:00", "")
    ]
    assert _drawn(clocks) == ["--:--:--"] * 3
