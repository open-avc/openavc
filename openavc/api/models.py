"""
Pydantic models for the REST API request/response bodies.
"""

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from openavc.cloud.address import DEFAULT_CLOUD_API_URL
from openavc.core.project_loader import MacroConfig, PanelPin, UIConfig
from openavc.drivers.ir_code import IR_REPEAT_MAX, IR_REPEAT_MIN
from openavc.utils.paths import is_safe_script_filename


class CommandRequest(BaseModel):
    command: str
    params: dict[str, Any] = {}
    #: The params holding a value saved on this system in the caller's own
    #: action (the UI Builder's Test of an action): filled where the driver
    #: marks the param secret, as the action's own press fills them
    #: (core/saved_params.py).
    saved: list[str] = []


class CommandFileBeginRequest(BaseModel):
    """Body for opening an upload for one file param of one command
    (``POST /api/devices/{id}/command-files`` and the Device Audit's twin).
    The command's ``accept`` and ``max_bytes`` are checked here, before any
    byte is sent."""

    model_config = ConfigDict(extra="forbid")

    command: str = Field(min_length=1, max_length=200)
    param: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)


class CommandRunRequest(BaseModel):
    """Body for ``POST /api/devices/{id}/command-runs``: a command that takes
    or hands back a file, its other params, and the upload that fills each
    file param."""

    model_config = ConfigDict(extra="forbid")

    command: str = Field(min_length=1, max_length=200)
    params: dict[str, Any] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict, max_length=16)


class SetupFileBeginRequest(BaseModel):
    """Open an upload for a setup action's file parameter."""

    model_config = ConfigDict(extra="forbid")

    param: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=1024)
    size: int = Field(ge=0)


class RawSendRequest(BaseModel):
    """Body for ``POST /api/devices/{id}/send-raw`` — the device-page
    "Send raw" box. ``data`` is the literal command string; the driver encodes
    escape sequences and appends the device's line terminator on send."""

    data: str


class IRImportRequest(BaseModel):
    """Body for ``POST /api/devices/{bridge_id}/ir-import`` — convert a
    bridge-native wire code (e.g. a Global Cache ``sendir`` string an integrator
    typed) to canonical Pronto hex for storage in a code-set."""

    wire: str


class IREmitRequest(BaseModel):
    """Body for ``POST /api/devices/{bridge_id}/ir-emit`` — the bridge card's
    raw IR-emit diagnostic and the IR Codes editor's Test. Fires an arbitrary
    Pronto code out one of the bridge's emitter ports, independent of any
    device's code-set. ``port`` is the bridge port id (e.g. ``ir:1``);
    ``repeat`` is the emit repeat count, a whole number from 1 to 50
    (``drivers/ir_code``), anything else refused."""

    port: str
    pronto: str
    repeat: int = Field(1, ge=IR_REPEAT_MIN, le=IR_REPEAT_MAX, strict=True)


class ActionInvokeRequest(BaseModel):
    """Body for ``POST /api/devices/{id}/actions/{action_id}``.

    ``params`` are collected from the action's input dialog (keyed by the
    action's declared param names). A no-param action sends an empty dict.
    """

    params: dict[str, Any] = {}
    files: dict[str, str] = Field(default_factory=dict, max_length=16)


class HeldMacrosRequest(BaseModel):
    """The macros and UI an editor holds unsaved, each read as the project file
    reads it. A part left out is the saved project's."""

    macros: list[MacroConfig] = Field(default_factory=list)
    ui: UIConfig = Field(default_factory=UIConfig)

    def held_parts(self) -> dict[str, Any]:
        """The parts posted, to put in place of the saved project's."""
        return {name: getattr(self, name) for name in self.model_fields_set}


class StateSetRequest(BaseModel):
    value: Any


class SavedParamRequest(BaseModel):
    """A secret command parameter to save on this system (POST /api/saved-params)."""

    value: str = Field(min_length=1, max_length=4096)


class DeviceResponse(BaseModel):
    id: str
    name: str
    driver: str
    connected: bool
    state: dict[str, Any] = {}
    commands: dict[str, Any] = {}


class StatusResponse(BaseModel):
    status: str
    uptime_seconds: float
    project_name: str
    device_count: int
    macro_count: int
    ws_clients: int


class ErrorResponse(BaseModel):
    error: str
    detail: str = ""


class DeviceUpdateRequest(BaseModel):
    name: str | None = None
    driver: str | None = None
    config: dict[str, Any] | None = None
    enabled: bool | None = None
    # Child-entity metadata (user labels / per-child config) keyed by
    # child_type -> padded local_id -> {label, config}. Declared so an
    # explicit edit round-trips instead of being dropped by extra='ignore'.
    # Omitted/None means "leave the existing map untouched" — the common
    # name/driver/config edit must not wipe it.
    child_entities: dict[str, Any] | None = None


class OwnProtocolRowsRequest(BaseModel):
    """The settings whose own protocol to read: the device page's copy of a
    device's config; left out, the device's saved settings."""

    config: dict[str, Any] | None = None


_SCRIPT_ID_RE = re.compile(r"^[a-z0-9_]+$")


class ScriptCreateRequest(BaseModel):
    id: str
    file: str
    description: str = ""
    source: str = ""
    enabled: bool = True

    @field_validator("id")
    @classmethod
    def validate_id(cls, v: str) -> str:
        if not v or not _SCRIPT_ID_RE.fullmatch(v):
            raise ValueError("Script ID must be lowercase alphanumeric with underscores")
        return v

    @field_validator("file")
    @classmethod
    def validate_file(cls, v: str) -> str:
        # A script file is a flat .py basename under scripts/ — reject path
        # separators, `..`, and non-.py extensions so a request can't write
        # into a nested subdir or drop a non-Python file. (safe_path_within at
        # the write site blocks escaping scripts/, but not these shapes.)
        if not is_safe_script_filename(v):
            raise ValueError(
                "Script file must be a plain .py filename "
                "(letters, numbers, hyphens, underscores), no path separators"
            )
        return v


class DriverDefinitionRequest(BaseModel):
    # The YAML driver schema is intentionally extensible — fields like
    # `discovery`, `device_settings`, `simulator`, `help`, `on_connect`,
    # `auth`, `protocols`, `min_platform_version`, etc. are read by the
    # ConfigurableDriver runtime and validated by
    # `validate_driver_definition()` in driver_loader.py. This API model
    # acts only as a transit container; allow extra fields so they survive
    # the round-trip to disk instead of being silently stripped.
    # The full field set lives in the contract registry
    # (openavc/drivers/spec.py FIELDS); a test pins every field declared
    # here to a registry entry.
    model_config = ConfigDict(extra="allow")

    # Every field but the id carries whatever the request holds, typed Any on
    # purpose: whether a value is the kind the driver format declares is the
    # driver checker's to say, in the sentence that names the field and the
    # fix (``check_driver_definition``, which the save runs strict), and a null
    # section is read as absent there, as everywhere. The id stays text: the
    # routes look the driver up by it before anything is checked.
    id: str
    name: Any
    manufacturer: Any = "Generic"
    category: Any = "utility"
    version: Any = "1.0.0"
    author: Any = "Community"
    description: Any = ""
    transport: Any = "tcp"
    delimiter: Any = "\\r"
    default_config: Any = {}
    config_schema: Any = {}
    state_variables: Any = {}
    commands: Any = {}
    responses: Any = []
    polling: Any = {}
    frame_parser: Any = None
    # Send-side packet framing — the send twin of frame_parser. Wraps every
    # byte-stream command in a computed-length binary header (e.g. eISCP).
    # Declared explicitly (like frame_parser) so the Driver Builder round-trips
    # it; the model is also extra='allow'.
    send_frame: Any = None
    # Quick Action strip declarations. Declared explicitly (the model is also
    # extra='allow') so the Driver Builder round-trips them to disk: actions is
    # the full form (kind:"command" promotes a command, kind:"setup" is a
    # provisioning wizard), quick_actions is the flat promote-these-commands sugar.
    actions: Any = []
    quick_actions: Any = []
    # Param-picker option providers — `options_state` /
    # `options_from` — and the free-text validators
    # — `min` / `max` / `pattern` — on a command or action param are
    # nested inside the untyped `commands` / `actions` dicts above, so they ride
    # through to disk and out to the IDE verbatim with no per-field model. (The
    # execute path, CommandRequest / ActionInvokeRequest, carries only param
    # *values*, so those models need nothing here.)


class TestCommandRequest(BaseModel):
    """Driver Builder live-test request.

    Two modes:

    1. Definition mode (preferred): caller provides the full driver
       `definition` (the live, possibly-unsaved YAML dict) along with
       `command_name` + `params` and any `config_overrides` (host, port,
       credentials). The endpoint instantiates a real ConfigurableDriver,
       runs auth + on_connect, then sends the named command — exactly
       matching the production code path.

    2. Raw mode (legacy fallback): caller provides `command_string` and
       a transport. The endpoint opens a transport, sends the bytes, and
       returns whatever comes back. No auth or on_connect. A serial port
       opens at the line settings a connect would use: the `definition`'s
       `default_config` with `config_overrides` over it, refused as the
       connect refuses them; 9600 8N1 when no `definition` is sent.
    """

    # Common — host is unused for serial; port carries the serial-port path
    # (e.g. "COM3", "/dev/ttyUSB0") for that transport.
    host: str = ""
    port: int | str = 23
    transport: str = "tcp"
    # Bounded: each test holds a real transport (and often a device's single
    # TCP control session) open for the full wait.
    timeout: float = Field(default=5.0, gt=0, le=60)

    # Definition mode
    definition: dict[str, Any] | None = None
    command_name: str | None = None
    params: dict[str, Any] = {}
    config_overrides: dict[str, Any] = {}
    # Definition mode, no device: build the command through the real driver
    # and report what it handed the transport, without connecting or sending.
    # Answers "what will this command put on the wire" while the author is
    # still typing it.
    dry_run: bool = False

    # Raw mode (legacy) — also used as the substituted display string in
    # responses so the UI can show what was actually sent.
    command_string: str = ""
    delimiter: str = "\\r"
    # Raw HTTP and TCP probes: the driver's ssl and verify_ssl, so the probe
    # goes where, and as, the driver's own connection does (HTTPS by
    # transport/endpoint.py's http_endpoint; TLS over TCP as the transport
    # ladder wraps it). Definition-mode tests read both from the driver config.
    ssl: bool = False
    verify_ssl: bool = True


class PythonDriverCreateRequest(BaseModel):
    id: str
    source: str


class CommunityDriverInstallRequest(BaseModel):
    driver_id: str
    file_url: str
    min_platform_version: str | None = None


class InstallMissingDriversRequest(BaseModel):
    driver_ids: list[str]


# --- Project Library ---


class LibrarySaveRequest(BaseModel):
    id: str
    name: str
    description: str = ""


class LibraryReplaceRequest(BaseModel):
    """A replace names its project in the path, so only the metadata is a body."""

    name: str
    description: str = ""


class LibraryOpenRequest(BaseModel):
    library_id: str
    project_name: str
    project_id: str | None = None


class LoginsPassphraseRequest(BaseModel):
    """A passphrase that seals device logins into an export, or opens the
    ones an import brought. Sent in a body, never in a URL, and never kept."""

    passphrase: str


class BackupFilesRequest(BaseModel):
    """Whether OpenAVC Cloud's backups of this system include its project files."""

    included: bool


class LibraryDuplicateRequest(BaseModel):
    new_id: str
    new_name: str


class LibraryUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None


class PanelUnlockRequest(BaseModel):
    """One typed PIN from a panel's lock screen.

    Held to what a PIN may be (``project_loader.PanelPin``), the box the
    attempt was typed into included: an attempt no project could hold is
    refused here rather than compared, and an anonymous caller cannot hand an
    open door's comparison a megabyte.
    """

    code: PanelPin = ""


class LiveNamesRequest(BaseModel):
    """The state keys of the live names on a page being edited."""

    keys: list[str] = Field(default_factory=list, max_length=4096)


class LiveNameChoicesRequest(BaseModel):
    """A control being edited, as the project would hold it, and the state keys
    of the live names it has."""

    element: dict[str, Any]
    chosen: list[str] = Field(default_factory=list, max_length=4096)


# --- Panel devices (approval) ---


class PanelDeviceApproveRequest(BaseModel):
    """Approve a waiting panel, optionally naming it. Blank means the default
    name (the platform and address it checked in from)."""

    name: str | None = Field(None, max_length=200)


class PanelDeviceRenameRequest(BaseModel):
    name: str = Field(..., max_length=200)


class PanelClaimRequest(BaseModel):
    """The body of the on-panel approval; the password rides in the
    ``Authorization`` header, never here."""

    name: str | None = Field(None, max_length=200)


# --- ISC ---


class ISCAuthKeyRequest(BaseModel):
    auth_key: str


class ISCSendRequest(BaseModel):
    instance_id: str
    event: str
    payload: dict[str, Any] = {}


class ISCBroadcastRequest(BaseModel):
    """Body for ``POST /api/isc/broadcast`` -- an event to every connected peer.

    Same shape as :class:`ISCSendRequest` minus the instance, because the whole
    mesh is the destination.
    """

    event: str
    payload: dict[str, Any] = {}


class ISCCommandRequest(BaseModel):
    instance_id: str
    device_id: str
    command: str
    params: dict[str, Any] = {}


class DeviceSettingRequest(BaseModel):
    value: Any


class PendingSettingsRequest(BaseModel):
    settings: dict[str, Any]


class CloudPairRequest(BaseModel):
    """Pairing body. The one request model in this file that REFUSES an unknown
    field, because the field it would swallow decides which cloud is contacted.

    Everything else here takes Pydantic's default ``extra='ignore'``, which is
    right when the cost of a misspelled field is that it does nothing.
    ``cloud_api_url`` defaults to the vendor's SaaS, so a caller who writes
    ``cloud_url`` instead does not get a no-op: the pairing token for their own
    cloud is posted to cloud.openavc.com, which refuses it, and the refusal
    reads like a bad token.
    """

    model_config = ConfigDict(extra="forbid")

    token: str
    cloud_api_url: str = DEFAULT_CLOUD_API_URL


class ChildEntityPatchRequest(BaseModel):
    """Patch body for ``PATCH /api/devices/{id}/children/{type}/{local_id}``.

    Both fields are optional. ``label`` updates the user-set friendly name
    (persisted to the project file and, when the child is registered,
    mirrored into the live state key ``device.<id>.<type>.<padded>.label``).
    ``config`` replaces the freeform per-child config dict.
    """

    label: str | None = None
    config: dict[str, Any] | None = None


class NetworkIPv4Request(BaseModel):
    """Body for ``POST /api/system/network/ipv4``.

    ``confirmed: false`` is a dry run: the server validates and returns
    warnings (e.g. gateway outside the subnet) without changing anything.
    ``confirmed: true`` applies the change, with automatic rollback if the
    connection fails to activate. ``go_back_unless_opened: true`` also puts
    the previous settings back when nobody opens the Programmer afterwards,
    for a change the dry run says it is offered for
    (``goes_back_after_minutes``).
    """

    connection: str
    method: str  # "auto" (DHCP) or "manual" (static)
    address: str | None = None  # CIDR, required when method == "manual"
    gateway: str | None = None
    dns: list[str] = []
    confirmed: bool = False
    go_back_unless_opened: bool = False


class WifiConnectRequest(BaseModel):
    ssid: str
    psk: str | None = None


class WifiRadioRequest(BaseModel):
    enabled: bool


class HostnameRequest(BaseModel):
    hostname: str


class AuditFollowsReport(BaseModel):
    """The problem report an audit follows: Run a Device Audit after Send
    names it, so the audit's report says which report it adds to."""

    model_config = ConfigDict(extra="forbid")

    report_id: str = Field(pattern=r"^[0-9a-fA-F-]{36}$")
    reference: str = Field(default="", max_length=32)


class AuditStartRequest(BaseModel):
    """Body for ``POST /api/audit/sessions``: the device to audit and how.

    ``pause`` lists the project devices to hold paused for the audit (the ones
    ``GET /api/audit/conflicts`` found at this address). ``extended`` is the
    slower check (ports 1 to 1024 as well, and a full SNMP read);
    ``snmp_communities`` are read communities to try after ``public``.
    ``from_device`` is the project device whose page started the audit; it is
    recorded only while that device connects to ``address``.
    ``follows_report`` is the problem report sent just before, when the audit
    was started from its Sent screen; it is recorded only with
    ``from_device``. Unknown fields are refused, so a field the server does
    not read cannot vanish.
    """

    model_config = ConfigDict(extra="forbid")

    address: str = Field(min_length=1, max_length=253)
    pause: list[str] = Field(default_factory=list, max_length=64)
    extended: bool = False
    snmp_communities: list[str] = Field(default_factory=list, max_length=8)
    from_device: str | None = Field(default=None, max_length=200)
    follows_report: AuditFollowsReport | None = None


class AuditDriverRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/driver``: the answer on "Which
    driver?". ``driver_id`` null means there is no driver for this device
    yet; the manufacturer, model and firmware are what the person says the
    device is, all optional."""

    model_config = ConfigDict(extra="forbid")

    driver_id: str | None = Field(default=None, max_length=200)
    manufacturer: str = Field(default="", max_length=200)
    model: str = Field(default="", max_length=200)
    firmware: str = Field(default="", max_length=200)


class AuditConnectionRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/connection``: the driver's
    connection settings (its ``config_schema`` fields, host and port among
    them). ``use_saved`` names a paused project device whose saved settings
    are the base, so its credentials never pass through the browser: a
    secret field left empty keeps the saved value."""

    model_config = ConfigDict(extra="forbid")

    config: dict[str, Any] = Field(default_factory=dict, max_length=128)
    use_saved: str | None = Field(default=None, max_length=200)


class AuditFrontPanelRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/front-panel``: after changing
    something on the device itself, whether OpenAVC showed the change."""

    model_config = ConfigDict(extra="forbid")

    answer: Literal["showed", "did_not", "could_not_try"]
    note: str = Field(default="", max_length=2000)


class AuditCommandRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/commands/{name}``: the
    command's parameters as the person filled them in. The platform's own
    parameter check runs on them before anything is sent. ``again`` is "Try
    again": the number of an earlier send of this command, whose values the
    server still holds (so a secret one never comes back from the browser);
    ``params`` is ignored with it."""

    model_config = ConfigDict(extra="forbid")

    params: dict[str, Any] = Field(default_factory=dict, max_length=64)
    again: int | None = Field(default=None, ge=1)
    # The upload that fills each file param (opened through
    # ``POST /api/audit/sessions/{id}/command-files``).
    files: dict[str, str] = Field(default_factory=dict, max_length=16)


class AuditAnswerRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/answers``: "Did the device do
    it?" for command number ``trial``, and an optional note."""

    model_config = ConfigDict(extra="forbid")

    trial: int = Field(ge=1)
    answer: Literal["yes", "no", "partly", "cant_tell"]
    note: str = Field(default="", max_length=2000)


class AuditSettingRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/settings/{key}``: the value
    to write, read back and put back. The platform's device-setting gate
    checks it (and puts it in the setting's declared type)."""

    model_config = ConfigDict(extra="forbid")

    value: Any


class AuditOutageMarkRequest(BaseModel):
    """Body for ``POST /api/audit/sessions/{id}/outage/mark``: the person says
    the device went off (turned off, cable out) or is back on."""

    model_config = ConfigDict(extra="forbid")

    mark: Literal["off", "on"]


class AuditTesterRequest(BaseModel):
    """Body for ``PATCH /api/audit/sessions/{id}/tester``: "About you" on the
    report, all optional, and whether to leave the serial number out."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=200)
    company: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=200)
    notes: str = Field(default="", max_length=4000)
    leave_out_serial: bool = False


class ProblemReportContext(BaseModel):
    """Where Report a problem was pressed, and what the page showed then
    (neither a command's failure nor a connection test is kept on the
    server, so the page sends it)."""

    model_config = ConfigDict(extra="forbid")

    source: Literal["driver_line", "offline_banner", "command_failure"] = "driver_line"
    error: str = Field(default="", max_length=4000)
    command: str = Field(default="", max_length=200)
    params: dict[str, Any] = Field(default_factory=dict)
    status: int | None = None
    code: str = Field(default="", max_length=100)


class ProblemReportRequest(BaseModel):
    """Body for ``POST /api/devices/{id}/problem-report``: what the person
    typed (all optional), and where the report was asked for."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(default="", max_length=10000)
    name: str = Field(default="", max_length=200)
    email: str = Field(default="", max_length=320)
    leave_out_serial: bool = False
    context: ProblemReportContext | None = None


class PickedParts(BaseModel):
    """What to save as a collection: controls on a page or the whole page
    (``controls`` left out), or macros or scripts by id. ``also`` is each offer
    taken, as ``[kind, id]``."""

    page: str = ""
    controls: list[str] | None = None
    macros: list[str] = []
    scripts: list[str] = []
    also: list[tuple[Literal["control", "page", "macro", "script"], str]] = []


class CollectionPreviewRequest(BaseModel):
    picked: PickedParts
    name: str = Field(default="Collection", min_length=1, max_length=100)


class CollectionSaveRequest(BaseModel):
    """``clash`` is what to do about one that has the name: ``replace`` or
    ``keep_both``. ``devices`` renames what a device is asked for as, and
    ``fixed`` names the types of child entity that always stay the same."""

    picked: PickedParts
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=2000)
    clash: Literal["", "replace", "keep_both"] = ""
    devices: dict[str, str] = {}
    fixed: dict[str, list[str]] = {}


class CollectionChangeRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, max_length=2000)


class CollectionAnswers(BaseModel):
    """What was chosen for each thing asked, by its key. An empty answer
    leaves it to be connected later."""

    answers: dict[str, str] = {}


class CollectionOpenRequest(BaseModel):
    """Open a collection in the project to change it."""

    #: Made by the sender, as an add's is.
    id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    version: str = ""


class CollectionKeepRequest(BaseModel):
    """Keep one that is open. ``seen`` is each line a person was shown of what
    it was answered with before: a thing and why it stays, or an offer's kind
    and id. ``also`` are the offers taken, and ``clash`` what to do about a
    collection that was changed since. ``as_mine`` keeps one that is in a
    driver as one of your own instead."""

    seen: list[tuple[str, str]] = Field(default_factory=list, max_length=5000)
    also: list[tuple[str, str]] = Field(default_factory=list, max_length=500)
    clash: Literal["", "replace", "keep_both"] = ""
    as_mine: bool = False


class CollectionCopyRequest(BaseModel):
    """Put a copy of a collection in an installed ``driver``, or among your
    own with none. ``clash`` is what to do about one there with its name."""

    driver: str = ""
    clash: Literal["", "replace", "keep_both"] = ""


class CollectionQuestions(CollectionAnswers):
    """``control`` asks only what that control of the add still needs."""

    control: str = ""


class CollectionList(BaseModel):
    """The control of an add to list everything its device has in."""

    control: str


class CollectionChecked(BaseModel):
    """One thing a person had to look at, as it is listed, and the names of
    what it was listed for. ``done`` false puts it back on the list."""

    note: str
    names: list[str]
    done: bool = True


class CollectionAddRequest(CollectionAnswers):
    """One add. ``id`` is the sender's own name for it: the same add sent
    again is answered with what it did. ``version`` is the collection's, when
    only that version will do. ``x`` and ``y`` are where it was dropped, in
    the page's arrangement ``layout``, the main one where none is said."""

    id: str = Field(pattern=r"^[A-Za-z0-9_-]{8,64}$")
    page: str = ""
    x: float | None = Field(default=None, allow_inf_nan=False)
    y: float | None = Field(default=None, allow_inf_nan=False)
    container: str = ""
    layout: str = ""
    version: str = ""
