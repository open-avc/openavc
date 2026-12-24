"""What a driver run's results support, pinned whole: the suggested catalog
confidence (every reason, in order, and the level), the catalog's driver test
report filled in from them (every field, the link, how a long one is cut),
and what the report says the driver test could not see.

Each case states the full result, never one sentence of it: a reordered
reason, a changed count or a field that moved is a failure here.
"""

from __future__ import annotations

import copy
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import pytest

from openavc.audit.confidence import TEST_REPORT_URL_MAX, driver_test_report, suggested_confidence
from openavc.audit.limits import driver_limits
from openavc.drivers.push import _open_http_listener
from openavc.drivers.spec import CONFIDENCE_LEVELS, TEST_REPORT_FIELDS


def _catalog(*names, **asks):
    """The driver's command list: each name, labelled in title case; ``asks``
    names those that ask before they are sent (what, the command list's
    ``confirm``, ``restarts_device_for`` or ``takes_file``, for the reader)."""
    return [
        {"name": name, "label": name.replace("_", " ").title(), "asks_first": name in asks,
         **asks.get(name, {})}
        for name in names
    ]


def _section(**over):
    """A connected run: every value reported, nothing mishandled, the driver's
    two commands tried (one answered Yes, one confirmed by its sets), one
    setting round-tripped."""
    section = {
        "driver": {"id": "acme_widget", "name": "Acme Widget", "version": "1.2.0",
                   "source": "catalog", "files": [{"name": "acme_widget.avcdriver"}]},
        "entered": {"manufacturer": "Acme", "model": "W-100", "firmware": "2.1"},
        "connection": {"transport": "tcp", "config": {"host": "10.0.0.50", "port": 4999}},
        "attempts": [_attempt()],
        "commands": {"catalog": _catalog("power_on", "set_volume"), "trials": [
            {"label": "Power On", "command": "power_on", "answer": {"answer": "yes"},
             "summary": "Power went from off to on."},
            {"label": "Set Volume", "command": "set_volume", "answer": None,
             "effects": [{"outcome": "confirmed"}], "summary": "Volume is now 40."},
        ]},
        "settings": {"trials": [{"label": "Name", "write": {"confirmed": True},
                                 "restore": {"confirmed": True}, "summary": "Read back."}]},
        "outages": [],
    }
    section.update(over)
    return section


def _attempt(**over):
    attempt = {
        "connected_at": 1.0, "contract": {"counts": {}},
        "traffic": {"sent": 10, "received": 12, "not_captured": False},
        "status_table": {"variables": [
            {"name": "power", "label": "Power", "reported": True},
            {"name": "last_error", "label": "Last Error", "reported": False},
        ]},
    }
    attempt.update(over)
    return attempt


def _variables(missing: int, last_error_reported: bool | None = None):
    rows = [{"name": "power", "label": "Power", "reported": True}]
    rows += [{"name": f"v{i}", "label": f"Value {i}", "reported": False} for i in range(missing)]
    if last_error_reported is not None:
        rows.append({"name": "last_error", "label": None, "reported": last_error_reported})
    return {"variables": rows}


def _trials(*trials):
    return {"trials": list(trials)}


CONNECTED = (True, "Connected.")
ANSWERED = (True, "The device answered (12 received).")
EVERY_VALUE = (True, "Every status value was reported (1 of 2, Last Error aside: the driver "
                     "writes it only when something goes wrong).")
HANDLED = (True, "Nothing came up that the driver could not handle.")
SETTING_BACK = (True, "Every setting written was read back and put back (1).")
SILENT_VALUES = (False, "None of the status values came from the device; any it shows are the "
                        "driver's own.")
COUNTS_AS = (
    "A command counts as confirmed when the person answered Yes, the values it should set "
    "read back, or, for a status query, its value came back."
)
GOOD_START = [CONNECTED, ANSWERED, EVERY_VALUE, HANDLED]
# The base run's commands: both tried, both confirmed.
BOTH_COMMANDS = [(True, "Every command tried was confirmed (2)."),
                 (True, "Every command was tried (2).")]
POWER_ON_YES = {"label": "Power On", "command": "power_on", "answer": {"answer": "yes"}}


def _not_captured_many_missing():
    section = _section()
    section["attempts"][0]["traffic"] = {"not_captured": True, "sent": 0, "received": 0}
    section["attempts"][0]["status_table"] = _variables(7, last_error_reported=False)
    return section


def _attempts(*attempts):
    return _section(attempts=list(attempts))


CONFIDENCE_CASES = {
    "not connected": (
        _attempts({"connected_at": None}, {}),
        None, [(False, "Did not connect.")],
    ),
    "full": (_section(), "full", [*GOOD_START, *BOTH_COMMANDS, SETTING_BACK]),
    "traffic not captured, more than five values missing, last_error unlabelled": (
        _not_captured_many_missing(),
        "partial",
        [CONNECTED, (False, "1 of 9 status values were reported. Never reported: Value 0, "
                            "Value 1, Value 2, Value 3, Value 4 and more (last_error aside: the "
                            "driver writes it only when something goes wrong)."),
         HANDLED, *BOTH_COMMANDS, SETTING_BACK],
    ),
    "two values missing, no last_error": (
        _attempts(_attempt(status_table=_variables(2))),
        "partial",
        [CONNECTED, ANSWERED,
         (False, "1 of 3 status values were reported. Never reported: Value 0, Value 1."),
         HANDLED, *BOTH_COMMANDS, SETTING_BACK],
    ),
    "last_error reported": (
        _attempts(_attempt(status_table=_variables(0, last_error_reported=True))),
        "full",
        [CONNECTED, ANSWERED, (True, "Every status value was reported (2 of 2)."), HANDLED,
         *BOTH_COMMANDS, SETTING_BACK],
    ),
    "the device sent nothing back": (
        _attempts(_attempt(traffic={"sent": 7, "received": 0, "not_captured": False})),
        "partial",
        [CONNECTED, (False, "The device sent nothing back to 7 messages."), SILENT_VALUES,
         HANDLED, *BOTH_COMMANDS, SETTING_BACK],
    ),
    "silent with no status table and no sent count": (
        _attempts(_attempt(traffic={"received": 0}, status_table=None)),
        "partial",
        [CONNECTED, (False, "The device sent nothing back to 0 messages."), SILENT_VALUES,
         HANDLED, *BOTH_COMMANDS, SETTING_BACK],
    ),
    "problems counted across every attempt, the last connected one read": (
        _attempts(
            {"connected_at": None, "contract": {"counts": {"unmatched_response": 2}}},
            {"connected_at": 1.0, "contract": {"counts": {"undeclared_state": 1, "x": 0}},
             "traffic": {"sent": 1, "received": 0}},
            _attempt(connected_at=5.0),
        ),
        "partial",
        [CONNECTED, ANSWERED, EVERY_VALUE,
         (False, "The driver could not handle something 3 times (a reply that matched none "
                 "of its rules, a status value it does not list)."),
         *BOTH_COMMANDS, SETTING_BACK],
    ),
    "a channel the device named beyond the roster is not the driver's to handle": (
        _attempts(_attempt(contract={"counts": {"child_unregistered": 12}})),
        "full", [*GOOD_START, *BOTH_COMMANDS, SETTING_BACK],
    ),
    "beside a reply no rule matched, only the driver's own count": (
        _attempts(_attempt(contract={"counts": {"child_unregistered": 12,
                                                "unmatched_response": 2}})),
        "partial",
        [CONNECTED, ANSWERED, EVERY_VALUE,
         (False, "The driver could not handle something 2 times (a reply that matched none "
                 "of its rules, a status value it does not list)."),
         *BOTH_COMMANDS, SETTING_BACK],
    ),
    "an error then a Yes for one command; the name falls back to the command": (
        _section(commands=_trials(
            {"label": "Mute", "command": "mute", "error": "refused"},
            {"label": "Mute", "command": "mute", "answer": {"answer": "yes"}},
            {"label": None, "command": "unmute", "answer": {"answer": "yes"}},
            {"command": "reboot", "answer": {"answer": "yes"}},
            {"label": "Reboot", "command": "reboot", "error": "x"},
        )),
        "partial",
        [*GOOD_START,
         (False, f"3 of 4 commands tried were confirmed. Not confirmed: Reboot. {COUNTS_AS}"),
         SETTING_BACK],
    ),
    "a Yes then an error keeps the Yes": (
        _section(commands=_trials(
            {"label": "Power On", "command": "power_on", "answer": {"answer": "yes"}},
            {"label": "Power On", "command": "power_on", "error": "busy"},
        )),
        "full",
        [*GOOD_START, (True, "Every command tried was confirmed (1)."), SETTING_BACK],
    ),
    "seven commands with no sets, none confirmed": (
        _section(commands=_trials(*(
            {"label": f"Cmd {i}", "command": f"c{i}", "answer": {"answer": "no"}}
            for i in range(7)
        ))),
        None,
        [*GOOD_START,
         (False, "0 of 7 commands tried were confirmed. Not confirmed: Cmd 0, Cmd 1, Cmd 2, "
                 f"Cmd 3, Cmd 4 and more. {COUNTS_AS} This driver does not say which value "
                 "Cmd 0, Cmd 1, Cmd 2, Cmd 3, Cmd 4 and more set, so only a Yes can confirm "
                 "them."),
         SETTING_BACK],
    ),
    "six commands with no sets: the sixth is the one more": (
        _section(commands=_trials(*({"label": f"Cmd {i}", "answer": None} for i in range(6)))),
        None,
        [*GOOD_START,
         (False, "0 of 6 commands tried were confirmed. Not confirmed: Cmd 0, Cmd 1, Cmd 2, "
                 f"Cmd 3, Cmd 4 and more. {COUNTS_AS} This driver does not say which value "
                 "Cmd 0, Cmd 1, Cmd 2, Cmd 3, Cmd 4 and more set, so only a Yes can confirm "
                 "them."),
         SETTING_BACK],
    ),
    "five commands with no sets are all named": (
        _section(commands=_trials(*({"label": f"Cmd {i}", "answer": None} for i in range(5)))),
        None,
        [*GOOD_START,
         (False, "0 of 5 commands tried were confirmed. Not confirmed: Cmd 0, Cmd 1, Cmd 2, "
                 f"Cmd 3, Cmd 4. {COUNTS_AS} This driver does not say which value "
                 "Cmd 0, Cmd 1, Cmd 2, Cmd 3 and Cmd 4 set, so only a Yes can confirm them."),
         SETTING_BACK],
    ),
    "the one command with no sets is named whatever its label is": (
        _section(commands=_trials(
            *({"label": f"C{i}", "effects": [{"outcome": "different"}]} for i in range(5)),
            {"label": 7},
        )),
        None,
        [*GOOD_START,
         (False, "0 of 6 commands tried were confirmed. Not confirmed: C0, C1, C2, C3, C4 and "
                 f"more. {COUNTS_AS} This driver does not say which value 7 sets, so only a Yes "
                 "can confirm it."),
         SETTING_BACK],
    ),
    "two with no sets among others not confirmed": (
        _section(commands=_trials(
            {"label": "Mute", "answer": None},
            {"label": "Unmute", "answer": {"answer": "partly"}},
            {"label": "Input", "answer": None, "effects": [{"outcome": "different"}]},
            {"label": "Query", "answer": None, "query": {"outcome": "no_reply"}},
            {"label": "Bad", "error": "nope"},
        )),
        None,
        [*GOOD_START,
         (False, "0 of 5 commands tried were confirmed. Not confirmed: Mute, Unmute, Input, "
                 f"Query, Bad. {COUNTS_AS} This driver does not say which value Mute and "
                 "Unmute set, so only a Yes can confirm them."),
         SETTING_BACK],
    ),
    "every declared effect, or the query, must read back": (
        _section(commands=_trials(
            {"label": "Input", "answer": None,
             "effects": [{"outcome": "confirmed"}, {"outcome": "already"}]},
            {"label": "Level", "answer": None,
             "effects": [{"outcome": "confirmed"}, {"outcome": "unchanged"}]},
            {"label": "Q", "answer": None, "query": {"outcome": "reported"}, "effects": []},
        )),
        "partial",
        [*GOOD_START,
         (False, f"2 of 3 commands tried were confirmed. Not confirmed: Level. {COUNTS_AS}"),
         SETTING_BACK],
    ),
    "no commands and no settings": (
        _section(commands=None, settings=None),
        None, [*GOOD_START, (False, "No command was tried.")],
    ),
    "settings written that did not round-trip": (
        _section(commands=_trials(), settings=_trials(
            {"write": {"confirmed": True}, "restore": {"confirmed": True}},
            {"write": {"confirmed": True}, "restore": {"confirmed": False}},
            {"write": None, "restore": {"confirmed": True}},
        )),
        None,
        [*GOOD_START, (False, "No command was tried."),
         (False, "2 of 3 settings written were not both read back and put back.")],
    ),
    "one command tried of the driver's four: partial, the rest named": (
        _section(commands={"catalog": _catalog("power_on", "power_off", "set_volume", "mute"),
                           "trials": [POWER_ON_YES]}),
        "partial",
        [*GOOD_START, (True, "Every command tried was confirmed (1)."),
         (False, "1 of 4 commands were tried. Not tried: Power Off, Set Volume, Mute."),
         SETTING_BACK],
    ),
    "a command sent twice counts once; past five untried, and more": (
        _section(commands={"catalog": _catalog("power_on", *(f"c{i}" for i in range(6))),
                           "trials": [POWER_ON_YES, POWER_ON_YES]}),
        "partial",
        [*GOOD_START, (True, "Every command tried was confirmed (1)."),
         (False, "1 of 7 commands were tried. Not tried: C0, C1, C2, C3, C4 and more."),
         SETTING_BACK],
    ),
    "every command that asks before it is sent may be left untried": (
        _section(commands={
            "catalog": _catalog(
                "power_on", "factory_reset", "reboot", "load_preset", "save_backup",
                factory_reset={"confirm": "Erase every setting?"},
                reboot={"restarts_device_for": 30},
                load_preset={"takes_file": True},
                save_backup={"returns_file": True},
            ),
            "trials": [POWER_ON_YES],
        }),
        "full",
        [*GOOD_START, (True, "Every command tried was confirmed (1)."),
         (True, "Every command was tried except Factory Reset, Reboot, Load Preset and Save "
                "Backup, which ask before they are sent, so Full support does not need them."),
         SETTING_BACK],
    ),
    "one that asks first, named beside the ones not tried": (
        _section(commands={"catalog": _catalog("power_on", "mute", "reboot",
                                               reboot={"restarts_device_for": 30}),
                           "trials": [POWER_ON_YES]}),
        "partial",
        [*GOOD_START, (True, "Every command tried was confirmed (1)."),
         (False, "1 of 3 commands were tried. Not tried: Mute. Reboot asks before it is "
                 "sent, so Full support does not need it."),
         SETTING_BACK],
    ),
    "one that asks first, once tried, must be confirmed like any other": (
        _section(commands={"catalog": _catalog("power_on", "reboot",
                                               reboot={"confirm": "Restart it?"}),
                           "trials": [POWER_ON_YES,
                                      {"label": "Reboot", "command": "reboot", "error": "x"}]}),
        "partial",
        [*GOOD_START,
         (False, f"1 of 2 commands tried were confirmed. Not confirmed: Reboot. {COUNTS_AS}"),
         (True, "Every command was tried (2)."),
         SETTING_BACK],
    ),
    "a driver with no commands has none to try": (
        _section(commands={"catalog": [], "trials": []}),
        "full",
        [*GOOD_START, (True, "The driver has no commands."), SETTING_BACK],
    ),
    "a driver with commands, none tried": (
        _section(commands={"catalog": _catalog("power_on"), "trials": []}),
        None,
        [*GOOD_START, (False, "No command was tried."), SETTING_BACK],
    ),
    "one command with no sets, a can't-tell answer": (
        _section(commands=_trials({"label": "Mute", "answer": {"answer": "cant_tell"}})),
        None,
        [*GOOD_START,
         (False, f"0 of 1 commands tried were confirmed. Not confirmed: Mute. {COUNTS_AS} "
                 "This driver does not say which value Mute sets, so only a Yes can confirm "
                 "it."),
         SETTING_BACK],
    ),
}


@pytest.mark.parametrize("name", list(CONFIDENCE_CASES))
def test_the_suggested_confidence_says_every_reason_in_order(name):
    section, level, reasons = CONFIDENCE_CASES[name]
    before = copy.deepcopy(section)
    result = suggested_confidence(section)
    assert result == {
        "level": level,
        "reasons": [{"held": held, "text": text} for held, text in reasons],
    }
    assert section == before  # read, never written


def test_every_level_suggested_is_one_the_catalog_has():
    """The audit suggests the catalog's own levels, its two strongest, so a
    level the contract renames or reorders cannot drift from what the
    catalog's checks accept."""
    suggested = {level for _, level, _ in CONFIDENCE_CASES.values() if level is not None}
    assert suggested == set(CONFIDENCE_LEVELS[:2])


def _report(**over):
    report = {
        "generator": {"openavc_version": "9.9.9"},
        "device": {"reported": {"model": "W-100R", "firmware": "4.0.1.12",
                                "mac": "00:11:22:33:44:55"}},
        "target": {"address": "amp.local", "ip": "192.168.1.75", "hostname": "amp.local",
                   "local_ip": "192.168.1.2"},
    }
    report.update(over)
    return report


def _mixed_section():
    """Reported model and firmware, no connection, every kind of command
    outcome, a setting each way and three outages."""
    section = _section(
        driver={"id": "acme_widget", "source": "catalog"},
        entered={},
        connection=None,
        commands=_trials(
            {"label": "Power On", "answer": {"answer": "yes"},
             "summary": "it turned on at 192.168.1.75"},
            {"label": "Mute", "error": "refused by amp.local", "summary": ""},
            {"label": "Input", "answer": {"answer": "no"}, "summary": "nothing changed"},
            {"label": "Level", "answer": {"answer": "partly"}, "summary": "level moved"},
            {"label": "Clock", "answer": {"answer": "cant_tell"}, "summary": "unclear"},
            {"label": "Query", "answer": None, "query": {"outcome": "reported"},
             "summary": "it reported 10.1.1.1"},
        ),
        settings=_trials(
            {"key": "name", "write": {"confirmed": True}, "restore": {"confirmed": True},
             "summary": "ok"},
            {"label": "Room", "write": {"confirmed": False}, "summary": "not read back"},
        ),
        outages=[
            {"kind": "power_cycle", "summary": "came back after 30 s from 192.168.1.2"},
            {"kind": "cable_pull", "summary": ""},
            {"summary": "no kind"},
        ],
    )
    section["suggested_confidence"] = suggested_confidence(section)
    return section


def test_the_test_report_sorts_every_result_and_takes_every_address_out():
    filled = driver_test_report(_report(), _mixed_section())
    assert filled["fields"] == {
        "title": "[Test report] acme_widget on W-100R",
        "driver": "acme_widget",
        "models": "W-100R",
        "firmware": "4.0.1.12",  # looks like an address, and is left alone
        "transport": "",
        "worked": "\n".join([
            "Connected.",
            "The device answered (12 received).",
            "Every status value was reported (1 of 2, Last Error aside: the driver writes it "
            "only when something goes wrong).",
            "Nothing came up that the driver could not handle.",
            "Power On: It turned on at [address]",
            "Query: It reported [address]",
            "Setting name: ok",
            "Power cycle: came back after 30 s from [address]",
            ": no kind",
        ]),
        "didnt": "\n".join([
            "2 of 6 commands tried were confirmed. Not confirmed: Mute, Input, Level, Clock. "
            f"{COUNTS_AS} This driver does not say which value Input, Level and Clock set, so "
            "only a Yes can confirm them.",
            "1 of 2 settings written were not both read back and put back.",
            "Mute: Not accepted: refused by [address]",
            "Input: Nothing changed (the person said it did not happen)",
            "Level: Level moved (the person said it partly happened)",
            "Setting Room: not read back",
        ]),
        "notes": "From an OpenAVC device audit (OpenAVC 9.9.9). The audit suggests "
                 "confidence: partial.",
    }
    # The link carries every non-empty field, in the form's order, nothing cut.
    query = parse_qs(urlsplit(filled["url"]).query)
    assert list(query) == ["template", "title", "driver", "models", "firmware", "worked",
                           "didnt", "notes"]
    assert {k: v[0] for k, v in query.items() if k != "template"} == {
        k: v for k, v in filled["fields"].items() if v
    }


def test_the_test_report_with_nothing_to_name_the_model_or_level():
    section = _section(
        driver={"id": "acme_widget", "version": None, "source": "catalog",
                "files": [{"name": ""}, {}]},
        connection={"transport": "http", "config": {}},
        entered={"model": "", "firmware": ""},
        commands=None, settings=None,
    )
    section["suggested_confidence"] = {
        "level": None, "reasons": [{"held": False, "text": "Did not connect."}],
    }
    filled = driver_test_report(_report(device={"reported": {}}, generator={}, target={}),
                                section)
    assert filled == {
        "url": "https://github.com/open-avc/openavc-drivers/issues/new?template="
               "driver-test-report.yml&title=%5BTest%20report%5D%20acme_widget%20on%20unknown"
               "%20model&driver=acme_widget&transport=http&didnt=Did%20not%20connect.&notes="
               "From%20an%20OpenAVC%20device%20audit%20%28OpenAVC%20None%29.",
        "fields": {
            "title": "[Test report] acme_widget on unknown model",
            "driver": "acme_widget",
            "models": "",
            "firmware": "",
            "transport": "http",
            "worked": "",
            "didnt": "Did not connect.",
            "notes": "From an OpenAVC device audit (OpenAVC None).",
        },
    }


def test_the_test_report_fills_the_form_s_own_fields_in_its_order():
    """The link names each field by the id the catalog's form gives it
    (``spec.TEST_REPORT_FIELDS``, which the driver library's tests hold its
    form to), so a field the form renames cannot drop out unseen."""
    filled = driver_test_report(_report(), _section())
    assert list(filled["fields"]) == ["title", *TEST_REPORT_FIELDS]


@pytest.mark.parametrize("source", ["imported", "built_in", None])
def test_no_test_report_for_a_driver_the_catalog_does_not_carry(source):
    section = _section()
    section["driver"]["source"] = source
    assert driver_test_report(_report(), section) is None


def test_a_link_too_long_cuts_what_worked_before_what_did_not():
    section = _section(commands=_trials(
        *({"label": f"Command {n}", "answer": {"answer": "yes"}, "summary": "w" * 150}
          for n in range(30)),
        *({"label": f"Broken {n}", "error": "e" * 150} for n in range(30)),
    ))
    section["suggested_confidence"] = suggested_confidence(section)
    filled = driver_test_report(_report(), section)
    assert len(filled["url"]) == 5960
    query = parse_qs(urlsplit(filled["url"]).query)
    assert query["worked"] == ["(more in the attached report)"]
    didnt = query["didnt"][0].split("\n")
    assert didnt == filled["fields"]["didnt"].split("\n")[:28] + ["(more in the attached report)"]
    # The record keeps everything the link could not.
    assert filled["fields"]["worked"].count("\n") == 35
    assert filled["fields"]["didnt"].count("\n") == 30
    assert len(filled["url"]) <= TEST_REPORT_URL_MAX


# ---------------------------------------------------------------------------
# What the driver test could not see
# ---------------------------------------------------------------------------


def _limit_attempt(not_captured=False, truncated=None, callbacks=(), counts=None):
    observer = SimpleNamespace(
        truncated_at=truncated, event_counts=dict(counts or {}),
        heard_on=lambda channel, direction: False,
    )
    return SimpleNamespace(
        to_dict=lambda: {"traffic": {"not_captured": not_captured}},
        sandbox=SimpleNamespace(
            observer=observer, push_channels=lambda: [_open_http_listener(u) for u in callbacks],
        ),
    )


def _outage(used, kind="cable_pull"):
    return SimpleNamespace(ping={"used": used}, to_dict=lambda: {"kind": kind})


def _run(index, name, listens, outages=()):
    return SimpleNamespace(
        index=index,
        choice=SimpleNamespace(identity={"name": name} if name else {}, driver_id="acme_x"),
        listens=listens, outages=list(outages),
    )


LIMIT_CASES = {
    "no runs at all": (SimpleNamespace(runs=None), [
        {"id": "no_driver_tested",
         "text": "No driver was tested; this report covers the network check only."},
    ]),
    "the person said there is no driver": (SimpleNamespace(runs=[], no_driver=True), [
        {"id": "no_driver_tested",
         "text": "The person said there is no driver for this device yet, so none was tested; "
                 "this report covers the network check only."},
    ]),
    "one chosen and not connected, one with nothing to say": (
        SimpleNamespace(runs=[_run(0, "Acme One", []), _run(1, None, [_limit_attempt()])]),
        [{"id": "driver_not_connected", "run": 0,
          "text": "Acme One was chosen, but the audit did not connect it."}],
    ),
    "every limit a connected run can have, once each": (
        SimpleNamespace(
            runs=[_run(0, "Acme Two", [
                _limit_attempt(True, 0.0, counts={"a": 50, "b": 51}),
                _limit_attempt(True, None, counts={"a": 1}),
            ], outages=[_outage(True, "power_cycle"), _outage(False),
                        _outage(False, "power_cycle")])],
            log=SimpleNamespace(dropped=1, keep=5000),
        ),
        [
            {"id": "traffic_not_captured", "run": 0,
             "text": "Acme Two manages its own connection, so its traffic was not captured."},
            {"id": "outage_by_marks", "run": 0,
             "text": "The device does not answer ping, so the times in Acme Two's cable pull "
                     "test come from the buttons pressed during it."},
            {"id": "traffic_truncated", "run": 0,
             "text": "Acme Two's traffic passed 20 MB, so the report keeps the first 20 MB "
                     "of it."},
            {"id": "events_capped", "run": 0,
             "text": "Where Acme Two did the same thing wrong more than 50 times, the report "
                     "keeps the first 50 in full and counts the rest."},
            {"id": "log_capped",
             "text": "OpenAVC wrote more than 5000 log lines about this audit; log.txt keeps "
                     "the first 5000."},
        ],
    ),
    "exactly as many events as are kept is not capped": (
        SimpleNamespace(runs=[_run(0, "Acme", [_limit_attempt(counts={"a": 50})])]),
        [],
    ),
    "a log that dropped nothing": (
        SimpleNamespace(runs=[_run(0, "Acme", [_limit_attempt()])],
                        log=SimpleNamespace(dropped=0, keep=9)),
        [],
    ),
}


@pytest.mark.parametrize("name", list(LIMIT_CASES))
def test_the_driver_limits_are_every_one_in_order(name):
    session, expected = LIMIT_CASES[name]
    assert driver_limits(session) == expected


def test_a_run_s_limits_come_in_one_order():
    url = "http://192.168.1.20:8080/api/push/audit-x"
    run = _run(0, "Acme Two", [
        _limit_attempt(True, 2.0, callbacks=[url], counts={"a": 51}),
    ], outages=[_outage(False)])
    assert [limit["id"] for limit in driver_limits(SimpleNamespace(runs=[run]))] == [
        "traffic_not_captured", "outage_by_marks", "traffic_truncated", "push_never_arrived",
        "events_capped",
    ]


def test_a_push_limit_is_said_once_per_run(monkeypatch):
    url = "http://192.168.1.20:8080/api/push/audit-x"
    run = _run(0, "Acme Speaker", [_limit_attempt(callbacks=[url]),
                                   _limit_attempt(callbacks=["http://other/"])])
    session = SimpleNamespace(runs=[run, _run(1, "Acme Quiet", [_limit_attempt()])])
    limits = driver_limits(session)
    assert [(x["id"], x["run"], x["channels"]) for x in limits] == [
        ("push_never_arrived", 0, [{"channel": "http_listener", "where": url}]),
    ]


class _Footprint:
    """A network check's footprint carrying one limit of its own."""

    def to_dict(self):
        return {"limits": [{"id": "snmp_not_answered", "text": "SNMP did not answer."}]}


def _limits_of(check_state: str) -> list[str]:
    from openavc.audit.report import build_report
    from openavc.audit.session import AuditOptions, AuditSession, AuditTarget

    session = AuditSession("lim", AuditTarget("10.0.0.5", "10.0.0.5"), AuditOptions())
    if check_state == "finished":
        session.footprint = _Footprint()
    elif check_state == "running":
        session.check = SimpleNamespace(status="running", footprint=_Footprint())
    return [limit["id"] for limit in build_report(session)["limits"]]


@pytest.mark.parametrize("check_state,ids", [
    ("not run", ["check_not_run", "no_driver_tested"]),
    ("running", ["check_unfinished", "snmp_not_answered", "no_driver_tested"]),
    ("finished", ["snmp_not_answered", "no_driver_tested"]),
])
def test_the_report_s_limits_are_the_check_s_state_then_its_own_then_the_drivers(
    check_state, ids,
):
    assert _limits_of(check_state) == ids
