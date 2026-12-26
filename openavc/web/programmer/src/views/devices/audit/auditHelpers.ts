/**
 * Device audit wizard: the logic and the words, kept out of the components so
 * they can be tested without a browser.
 */
import { describeSize } from "../../../components/shared/commandFiles";
import type {
  AuditActivity,
  AuditActivityKey,
  AuditChangedValue,
  AuditCommandAnswer,
  AuditCommandInfo,
  AuditCommands,
  AuditCommandTrial,
  AuditConflictDevice,
  AuditDriverRun,
  AuditListen,
  AuditMovedValue,
  AuditOutage,
  AuditPreviewStage,
  AuditPreviewStep,
  AuditStatusVariable,
  AuditTrafficEntry,
  AuditReport,
  AuditReportDriver,
  AuditSessionState,
  AuditSettingInfo,
  AuditSettings,
  AuditTimelineEntry,
  AuditVerdict,
  AuditWebPage,
} from "../../../api/auditClient";
import type { DiscoveryEvidence } from "../../../api/discoveryClient";
import { spokenValue } from "../../../components/shared/booleanWords";
import { CONFIDENCE_WORDS } from "../../../components/shared/confidenceLevels";

export type AuditStep =
  | "target"
  | "network"
  | "driver"
  | "connection"
  | "listen"
  | "commands"
  | "outage"
  | "report";

/** The steps this wizard has, in order, with their rail labels. */
export const AUDIT_STEPS: { key: AuditStep; label: string }[] = [
  { key: "target", label: "Device" },
  { key: "network", label: "Network check" },
  { key: "driver", label: "Driver" },
  { key: "connection", label: "Connection" },
  { key: "listen", label: "Connect and listen" },
  { key: "commands", label: "Commands" },
  { key: "outage", label: "Power and cable" },
  { key: "report", label: "Report" },
];

/** What each network-check activity is called on screen, in order. */
export const ACTIVITY_LABELS: Record<AuditActivityKey, string> = {
  address: "Checking the address",
  ports: "Open ports",
  greetings: "What each port says",
  web: "Web pages and certificates",
  announcements: "Network announcements",
  snmp: "SNMP",
  probes: "Each driver's identification check",
};

export const ACTIVITY_ORDER: AuditActivityKey[] = [
  "address", "ports", "greetings", "web", "announcements", "snmp", "probes",
];

/** The step to show for a session: where a reopened wizard picks up. */
export function stepFor(session: AuditSessionState | null): AuditStep {
  if (!session) return "target";
  if (session.steps.includes("report")) return "report";
  if (session.steps.includes("outage")) return "outage";
  if (session.steps.includes("commands")) return "commands";
  if (session.steps.includes("listen")) return "listen";
  if (session.steps.includes("connection")) return "connection";
  if (session.steps.includes("driver")) return "driver";
  return "network";
}

/** True once the network check has been started (a report can be taken). */
export function checkStarted(session: AuditSessionState | null): boolean {
  const status = session?.check?.status;
  return !!status && status !== "idle";
}

/** What an audit that has ended says about its report. A report is saved
 *  whenever the network check started, so with no report name either it
 *  never did or the save failed. */
export function endedReportText(session: AuditSessionState): string {
  if (session.report_name) {
    return `What it found up to then is saved in its report, ${session.report_name}.`;
  }
  if (session.status === "gone") {
    return "If it saved a report, the report is under Recent reports when you start a new audit.";
  }
  if (!checkStarted(session)) return "It ended before the network check, so there is no report.";
  return "Its report could not be saved.";
}

/**
 * One WebSocket message applied to what the wizard holds. Messages for
 * another session are ignored. Returns new objects only when something
 * changed, so a store keeps its references otherwise.
 */
export function applyAuditMessage(
  session: AuditSessionState | null,
  timeline: AuditTimelineEntry[],
  msg: Record<string, unknown>,
): { session: AuditSessionState | null; timeline: AuditTimelineEntry[] } {
  if (!session || msg.session_id !== session.session_id) return { session, timeline };
  if (msg.type === "audit.state" && msg.state && typeof msg.state === "object") {
    return { session: msg.state as AuditSessionState, timeline };
  }
  if (msg.type === "audit.progress" && msg.activity && session.check) {
    const activity = msg.activity as AuditActivity;
    const activities = session.check.activities.map((a) =>
      a.key === activity.key ? activity : a,
    );
    return { session: { ...session, check: { ...session.check, activities } }, timeline };
  }
  if (msg.type === "audit.timeline" && msg.entry) {
    return { session, timeline: [...timeline, msg.entry as AuditTimelineEntry] };
  }
  if (msg.type === "audit.listen" && typeof msg.run === "number" && msg.listen && session.runs) {
    const index = msg.run;
    if (!session.runs.some((r) => r.index === index)) return { session, timeline };
    const runs = session.runs.map((r) =>
      r.index === index ? { ...r, listen: msg.listen as AuditListen } : r,
    );
    return { session: { ...session, runs }, timeline };
  }
  if (msg.type === "audit.commands" && typeof msg.run === "number" && msg.commands && session.runs) {
    const index = msg.run;
    if (!session.runs.some((r) => r.index === index)) return { session, timeline };
    const update = msg.commands as Partial<AuditCommands>;
    const runs = session.runs.map((r) =>
      r.index === index ? { ...r, commands: mergeCommands(r.commands, update) } : r,
    );
    return { session: { ...session, runs }, timeline };
  }
  if (msg.type === "audit.outage" && typeof msg.run === "number" && msg.outage && session.runs) {
    const index = msg.run;
    if (!session.runs.some((r) => r.index === index)) return { session, timeline };
    const outage = msg.outage as AuditOutage;
    const runs = session.runs.map((r) => {
      if (r.index !== index) return r;
      const kept = r.outages ?? [];
      const at = kept.findIndex((o) => o.number === outage.number);
      return {
        ...r,
        outages: at >= 0 ? kept.map((o, i) => (i === at ? outage : o)) : [...kept, outage],
      };
    });
    return { session: { ...session, runs }, timeline };
  }
  if (msg.type === "audit.settings" && typeof msg.run === "number" && msg.settings && session.runs) {
    const index = msg.run;
    if (!session.runs.some((r) => r.index === index)) return { session, timeline };
    const update = msg.settings as Partial<AuditSettings>;
    const runs = session.runs.map((r) =>
      r.index === index ? { ...r, settings: mergeSettings(r.settings, update) } : r,
    );
    return { session: { ...session, runs }, timeline };
  }
  return { session, timeline };
}

/** An ``audit.settings`` update applied to a run's settings: the setting
 *  trial that changed (merged by its number) and the list as it stands. */
export function mergeSettings(
  before: AuditSettings | undefined,
  update: Partial<AuditSettings>,
): AuditSettings {
  const base: AuditSettings = before ?? { catalog: [], current: null, trials: [] };
  let trials = base.trials;
  for (const t of update.trials ?? []) {
    const at = trials.findIndex((x) => x.number === t.number);
    trials = at >= 0 ? trials.map((x, i) => (i === at ? t : x)) : [...trials, t];
  }
  return {
    catalog: update.catalog ?? base.catalog,
    current: update.current !== undefined ? update.current : base.current,
    trials,
  };
}

/**
 * What "Update to X" on Which driver? also does: the installed driver is the
 * one every project device on it runs, wherever it connects.
 */
export function updateNote(projectDevices: number): string {
  if (projectDevices <= 0) return "";
  const one = projectDevices === 1;
  return (
    `Updating also updates the ${one ? "device" : `${projectDevices} devices`} in this project ` +
    `that ${one ? "uses" : "use"} this driver, and ${one ? "it reconnects" : "they reconnect"} ` +
    `with the new version.`
  );
}

function wordList(words: string[]): string {
  if (words.length < 2) return words[0] ?? "";
  return `${words.slice(0, -1).join(", ")} and ${words[words.length - 1]}`;
}

/**
 * What the Report step says before the download when a credential the person
 * typed is the driver's published default: one sentence per driver run.
 */
export function publishedSecretNotices(runs: AuditDriverRun[] | undefined): string[] {
  return (runs ?? [])
    .filter((run) => (run.published_secrets ?? []).length > 0)
    .map((run) => {
      const labels = run.published_secrets!.map((label) =>
        /^[A-Z][a-z ]*$/.test(label) ? label.toLowerCase() : label,
      );
      const many = labels.length > 1;
      const driver = run.choice.identity?.name || run.choice.driver_id;
      return (
        `The ${wordList(labels)} used for ${driver} ${many ? "are" : "is"} the driver's ` +
        `published default. The report masks ${many ? "them" : "it"} where ${many ? "they were" : "it was"} ` +
        `sent, but anyone can read the default in the driver.`
      );
    });
}

/**
 * An ``audit.commands`` update applied to a run's commands: it carries the
 * trial that changed (merged by its number), the batch and what is current,
 * and the command list and the picker values only when those changed.
 */
export function mergeCommands(
  before: AuditCommands | undefined,
  update: Partial<AuditCommands>,
): AuditCommands {
  const base: AuditCommands = before ?? {
    catalog: [], picker_state: {}, batch: null, current: null, trials: [], changed: [],
  };
  let trials = base.trials;
  for (const t of update.trials ?? []) {
    const at = trials.findIndex((x) => x.number === t.number);
    trials = at >= 0 ? trials.map((x, i) => (i === at ? t : x)) : [...trials, t];
  }
  return {
    catalog: update.catalog ?? base.catalog,
    picker_state: update.picker_state ?? base.picker_state,
    batch: update.batch !== undefined ? update.batch : base.batch,
    auto: update.auto !== undefined ? update.auto : base.auto,
    current: update.current !== undefined ? update.current : base.current,
    trials,
    changed: update.changed ?? base.changed,
  };
}

/** A command, the status queries or the automatic commands are being sent
 *  or watched. */
export function commandsSending(commands: AuditCommands | undefined): boolean {
  if (!commands) return false;
  return commands.current != null || commands.batch?.status === "running" || commands.auto?.status === "running";
}

/** The automatic commands cannot start: something else is being sent or
 *  watched (a command, the status queries, a setting). */
export function autoHeld(commands: AuditCommands | undefined, settingBusy: boolean): boolean {
  if (commands?.auto?.status === "running") return false;
  return commandsSending(commands) || settingBusy;
}

/** The automatic commands have something to show: a command to try, one
 *  that cannot be tried and why, or a run. */
export function autoPassShown(auto: AuditCommands["auto"]): boolean {
  if (!auto) return false;
  return auto.can_try > 0 || auto.not_tried.length > 0 || auto.status !== "idle";
}

/** The tag a command's row shows when the automatic commands sent it. */
export function autoPassTag(trial: AuditCommandTrial): string {
  if (!trial.audit_pass) return "";
  return trial.audit_pass.role === "put_back" ? `automatic, to put command ${trial.audit_pass.of} back` : "automatic";
}

/** A changed value as a line reads it: "Input: not reported before, hdmi2
 *  now (after 3. Set Input)". */
export function changedText(item: AuditChangedValue): string {
  const show = (v: unknown) => spokenValue(v, "not reported");
  const by = item.by ? ` (after ${item.by.number}. ${item.by.label})` : "";
  return `${item.label}: ${show(item.before)} before, ${show(item.now)} now${by}`;
}

/** "What changed", said in three parts: what the audit left changed, what was
 *  first reported during the audit (no reading before the first command, so
 *  nothing to set back to), and what changes without the audit. */
export function splitChanged(changed: AuditChangedValue[]): {
  left: AuditChangedValue[];
  first: AuditChangedValue[];
  moving: AuditChangedValue[];
} {
  const own = changed.filter((c) => !c.on_its_own);
  return {
    left: own.filter((c) => c.before !== null && c.before !== undefined),
    first: own.filter((c) => c.before === null || c.before === undefined),
    moving: changed.filter((c) => c.on_its_own),
  };
}

/** The values first reported during the audit, said once per command they
 *  followed: "Input 1 Level Meter: 0, Input 2 Level Meter: 3 (after 5.
 *  Meters On); Power: Yes (after 1. Power On)". */
export function firstReportedText(items: AuditChangedValue[]): string {
  const groups = new Map<number | null, { by: AuditChangedValue["by"]; values: string[] }>();
  for (const item of items) {
    const key = item.by ? item.by.number : null;
    const group = groups.get(key) ?? { by: item.by, values: [] };
    group.values.push(`${item.label}: ${spokenValue(item.now, "not reported")}`);
    groups.set(key, group);
  }
  return [...groups.values()]
    .map((g) => g.values.join(", ") + (g.by ? ` (after ${g.by.number}. ${g.by.label})` : ""))
    .join("; ");
}

/** A command's traffic as the step lists it: each entry, and a line where the
 *  server left entries out of the live view (the report keeps every one). */
export type TrafficRow =
  | { kind: "entry"; entry: AuditTrafficEntry }
  | { kind: "gap"; text: string };

export function trafficRows(traffic: AuditCommandTrial["traffic"]): TrafficRow[] {
  const rows: TrafficRow[] = [];
  const gaps = [...(traffic.gaps ?? [])].sort((a, b) => a.before - b.before);
  const gapRow = (count: number): TrafficRow => ({
    kind: "gap",
    text: `${count} more ${count === 1 ? "message" : "messages"} here; the report has every one.`,
  });
  traffic.entries.forEach((entry, i) => {
    for (const g of gaps) if (g.before === i) rows.push(gapRow(g.count));
    rows.push({ kind: "entry", entry });
  });
  for (const g of gaps) if (g.before >= traffic.entries.length) rows.push(gapRow(g.count));
  return rows;
}

/** Every command in one list: the driver's key ones first (the ones it puts
 *  on a device page, as the server marks them ``suggested``), then the rest,
 *  each part in the driver's order. */
export function commandOrder(catalog: AuditCommandInfo[]): AuditCommandInfo[] {
  return [...catalog.filter((c) => c.suggested), ...catalog.filter((c) => !c.suggested)];
}

/** Has this command been sent yet? The "Not tried yet" filter and the count
 *  read the same rule. */
export function notTried(command: AuditCommandInfo, trials: AuditCommandTrial[]): boolean {
  return !trials.some((t) => t.command === command.name);
}

/** A command matches a search by its label, its name or its help. */
export function commandMatches(command: AuditCommandInfo, search: string): boolean {
  const q = search.trim().toLowerCase();
  if (!q) return true;
  return [command.label, command.name, command.help].some((s) => s.toLowerCase().includes(q));
}

/** How many status queries "Run all status queries" would send: each one
 *  the server says is sendable without asking. */
export function batchableQueries(catalog: AuditCommandInfo[]): number {
  return catalog.filter((c) => c.query && c.sendable_without_asking).length;
}

/** What "Run all status queries" says about the queries it left for their
 *  own Send (the server's ``skipped``, by name), each by its label; "" when
 *  it left none. */
export function skippedQueriesLine(catalog: AuditCommandInfo[], skipped: string[]): string {
  if (skipped.length === 0) return "";
  const labels = skipped.map((name) => catalog.find((c) => c.name === name)?.label || name);
  return (
    "Not included, because each needs a value or a file, or has a warning to read before it " +
    `is sent: ${labels.join(", ")}. Send them one at a time below.`
  );
}

function plural(n: number, one: string, many: string): string {
  return `${n} ${n === 1 ? one : many}`;
}

export type CommandStatusKey =
  | "not_tried"
  | "watching"
  | "not_accepted"
  | "batch"
  | "waiting"
  | AuditCommandAnswer;

/** Where one command stands, from its tries (oldest first): its last try
 *  decides, and the person's answer is the word once there is one. */
/** The send a command's row and the count stand on: the person's own
 *  latest, else the latest sent automatically; one still being watched
 *  stands first whoever sent it. */
export function standingTrial(trials: AuditCommandTrial[]): AuditCommandTrial | undefined {
  const last = trials[trials.length - 1];
  if (!last || last.status !== "done") return last;
  return [...trials].reverse().find((t) => !t.audit_pass) ?? last;
}

export function commandStatus(trials: AuditCommandTrial[]): { key: CommandStatusKey; text: string } {
  const last = standingTrial(trials);
  if (!last) return { key: "not_tried", text: "Not tried yet" };
  if (last.status !== "done") return { key: "watching", text: "Watching" };
  if (last.error) return { key: "not_accepted", text: "Not accepted" };
  if (last.batch) return { key: "batch", text: "Sent with the status queries" };
  if (last.audit_pass && !last.answer) return { key: "batch", text: "Tried automatically" };
  if (!last.answer) return { key: "waiting", text: "Waiting for your answer" };
  const words: Record<AuditCommandAnswer, string> = {
    yes: "Worked", no: "Did not work", partly: "Partly worked", cant_tell: "Could not tell",
  };
  return { key: last.answer.answer, text: words[last.answer.answer] };
}

/** How far through the commands the person is: "3 of 58 commands tried,
 *  2 answered". A command counts as answered when the try it stands on
 *  (standingTrial) has an answer. The suggested ones have a line of their
 *  own (suggestedProgress). */
export function commandProgress(catalog: AuditCommandInfo[], trials: AuditCommandTrial[]): string {
  const n = catalog.length;
  if (n === 0) return "";
  const names = new Set(catalog.map((c) => c.name));
  const sent = new Map<string, AuditCommandTrial[]>();
  for (const t of trials) if (names.has(t.command)) sent.set(t.command, [...(sent.get(t.command) ?? []), t]);
  const last = new Map([...sent].map(([name, mine]) => [name, standingTrial(mine)]));
  const answered = [...last.values()].filter((t) => t?.answer).length;
  return last.size === 0
    ? `${plural(n, "command", "commands")}, none tried yet`
    : `${last.size} of ${plural(n, "command", "commands")} tried, ${answered} answered`;
}

/** The suggested commands not sent yet, in the driver's order. */
export function untriedSuggested(catalog: AuditCommandInfo[], trials: AuditCommandTrial[]): AuditCommandInfo[] {
  return catalog.filter((c) => c.suggested && notTried(c, trials));
}

/** Where the person is with the suggested commands: "Tried 1 of 5 suggested
 *  commands. Not tried yet: Recall Preset, Set Volume.", or "" when the
 *  driver suggests none. */
export function suggestedProgress(catalog: AuditCommandInfo[], trials: AuditCommandTrial[]): string {
  const n = catalog.filter((c) => c.suggested).length;
  if (n === 0) return "";
  const untried = untriedSuggested(catalog, trials);
  const tried = `Tried ${n - untried.length} of ${plural(n, "suggested command", "suggested commands")}.`;
  return untried.length === 0
    ? tried
    : `${tried} Not tried yet: ${untried.map((c) => c.label).join(", ")}.`;
}

/** A send the step asks "Did it happen?" about: one that finished, was
 *  accepted, and was not sent with the status queries. */
export function asksWhetherItHappened(trial: AuditCommandTrial): boolean {
  return trial.status === "done" && !trial.batch && !trial.error;
}

/** A command the person sent that "Did it happen?" still waits on them for:
 *  an automatic one is answered only if they choose to. */
export function awaitsAnAnswer(trial: AuditCommandTrial): boolean {
  return asksWhetherItHappened(trial) && !trial.audit_pass;
}

/** What the commands step says before the person leaves it: the suggested
 *  commands not tried, and the commands they sent that "Did it happen?" has
 *  no answer for (an automatic one may be answered, and is not asked for).
 *  Empty when there is nothing to say. */
export function commandsLeaveNotes(catalog: AuditCommandInfo[], trials: AuditCommandTrial[]): string[] {
  const notes: string[] = [];
  const untried = untriedSuggested(catalog, trials);
  if (untried.length > 0) {
    notes.push(
      `${untried.length === 1 ? "1 suggested command has" : `${untried.length} suggested commands have`} ` +
        `not been tried: ${untried.map((c) => c.label).join(", ")}.`,
    );
  }
  const asked = trials.filter(awaitsAnAnswer);
  const open = asked.filter((t) => !t.answer);
  if (open.length > 0) {
    const labels = [...new Set(open.map((t) => t.label))].join(", ");
    const which =
      open.length === asked.length
        ? asked.length === 1
          ? "the command sent"
          : `any of the ${asked.length} commands sent`
        : `${open.length} of the ${asked.length} commands sent`;
    notes.push(`"Did it happen?" has no answer for ${which} (${labels}).`);
  }
  return notes;
}

/** The device setting to try first: a name-like one (a string) if the
 *  audit can write one, else the first it can write; null when it can write none. */
/** How many of the driver's settings have been written: "12 settings, none
 *  tried yet", "2 of 12 settings tried" (a setting counts once however many
 *  times it was written). */
export function settingsCount(settings: { catalog: AuditSettingInfo[]; trials: { key: string }[] }): string {
  const n = settings.catalog.length;
  const tried = new Set(settings.trials.map((t) => t.key)).size;
  return tried === 0
    ? `${plural(n, "setting", "settings")}, none tried yet`
    : `${tried} of ${plural(n, "setting", "settings")} tried`;
}

export function suggestedSetting(catalog: AuditSettingInfo[]): string | null {
  const writable = catalog.filter((s) => s.can_write);
  const text = writable.find((s) => (s.definition.type ?? "string") === "string");
  return (text ?? writable[0])?.key ?? null;
}

/** One command's outcome in a sentence, as it stands now. Once its window
 *  has closed the server's sentence is the word (the timeline and the report
 *  say the same). */
export function trialOutcome(trial: AuditCommandTrial): string {
  if (trial.status === "sending") return "Sending.";
  if (trial.error) return `Not accepted: ${trial.error}`;
  if (trial.status === "done" && trial.summary) {
    return trial.summary.charAt(0).toUpperCase() + trial.summary.slice(1);
  }
  const { sent, received } = trial.traffic;
  const went = `Sent ${plural(sent, "message", "messages")}`;
  const back =
    received > 0
      ? `the device sent ${plural(received, "reply", "replies")}`
      : trial.status === "watching"
        ? "waiting for a reply"
        : "nothing came back";
  return `${went}; ${back}.`;
}

/** The live traffic the wizard keeps (the report has all of it). */
export const LIVE_TRAFFIC_KEPT = 500;

/** Append an ``audit.traffic`` batch to what the wizard shows. */
/** How many of one child type the driver found, by the type's own name:
 *  "Processing Objects: 4 found". */
export function childCountText(
  labels: { one: string; many: string } | undefined,
  ctype: string,
  count: number,
): string {
  const name = count === 1 ? labels?.one : labels?.many;
  return `${name || ctype}: ${count} found`;
}

/** The number a message about an audit carries: its own, or for the state
 *  sent on subscribing (which has none), the state's. */
export function messageSeq(msg: Record<string, unknown>): number | null {
  if (typeof msg.seq === "number") return msg.seq;
  const state = msg.state as { seq?: unknown } | undefined;
  return state && typeof state.seq === "number" ? state.seq : null;
}

/**
 * True when a session a request returned is older than what the wizard shows:
 * a message the server sent after the reply was taken has already been
 * applied. A reply can arrive after such a message (a driver that connects
 * at once says so before the Connect request has answered), and applying it
 * would put the older state back with nothing coming to correct it.
 */
export function isStaleReply(
  current: AuditSessionState | null,
  appliedSeq: number,
  next: AuditSessionState | null,
): boolean {
  return (
    !!current &&
    !!next &&
    next.session_id === current.session_id &&
    typeof next.seq === "number" &&
    next.seq < appliedSeq
  );
}

export function appendTraffic(
  kept: AuditTrafficEntry[],
  msg: Record<string, unknown>,
  sessionId: string | null,
): AuditTrafficEntry[] {
  if (msg.type !== "audit.traffic" || msg.session_id !== sessionId) return kept;
  const entries = (msg.entries as AuditTrafficEntry[] | undefined) ?? [];
  if (entries.length === 0) return kept;
  const next = [...kept, ...entries];
  return next.length > LIVE_TRAFFIC_KEPT ? next.slice(next.length - LIVE_TRAFFIC_KEPT) : next;
}

/** Keep listening is offered while the attempt is still listening or has
 *  finished listening with its driver up, and after a window that ended
 *  before the driver connected. An attempt that failed with an error has
 *  nothing running to listen with: Connect again starts a new one. */
export function canKeepListening(listen: AuditListen): boolean {
  if (listen.status === "failed") return !listen.error;
  return listen.status === "listening" || listen.status === "done" || listen.status === "not_connected";
}

/** Seconds left in the listening window, or null when not listening. */
export function secondsLeft(listen: AuditListen | undefined, now: number): number | null {
  if (!listen || !listen.ends_at) return null;
  if (listen.status !== "listening" && listen.status !== "not_connected") return null;
  return Math.max(0, Math.ceil(listen.ends_at - now));
}

/**
 * What the values a command sets read now ("Now: Volume 20"), so a person
 * knows the value to put back after trying it. The device's own values, and
 * a channel's or zone's when the command addresses one through its one
 * child_id parameter, whatever that parameter is called.
 */
export function nowReading(
  command: AuditCommandInfo,
  values: Record<string, string>,
  table: AuditListen["status_table"] | null | undefined,
): string {
  const vars = new Map((table?.variables ?? []).map((v) => [v.name, v]));
  const childParams = Object.entries(command.params ?? {}).filter(
    ([, p]) => p?.type === "child_id",
  );
  const [childParam, childDef] = childParams.length === 1 ? childParams[0] : ["", undefined];
  const child = childParam ? String(values[childParam] ?? "").trim() : "";
  const childType = childDef?.child_type;
  const shown = (v: unknown) => spokenValue(v, "not reported");
  const parts: string[] = [];
  for (const state of Object.keys(command.sets ?? {})) {
    const v = vars.get(state);
    if (v && v.value !== null && v.value !== undefined) {
      parts.push(`${v.label} ${shown(v.value)}`);
      continue;
    }
    if (!child) continue;
    for (const [ctype, kids] of Object.entries(table?.children ?? {})) {
      if (childType && ctype !== childType) continue;
      const id = Object.keys(kids).find((k) => k === child || Number(k) === Number(child));
      const value = id !== undefined ? kids[id]?.[state] : undefined;
      if (value !== null && value !== undefined) {
        parts.push(`${ctype} ${id} ${state} ${shown(value)}`);
        break;
      }
    }
  }
  return parts.length > 0 ? `Now: ${parts.join(", ")}` : "";
}

/** A status value as the table shows it. */
export function statusValue(v: AuditStatusVariable): string {
  if ((!v.reported && !v.set_by_driver) || v.value === null || v.value === undefined) {
    return "Not reported";
  }
  const shown = spokenValue(v.value, "not reported");
  return v.reported ? shown : `${shown} (set by the driver, not reported by the device)`;
}

/** The sentence the first step shows about project devices at the address. */
export function pauseNotice(devices: AuditConflictDevice[]): string {
  if (devices.length === 0) return "";
  const names = devices.filter((d) => d.running !== false).map((d) => d.device_name);
  const idle = devices.filter((d) => d.running === false).map((d) => d.device_name);
  const parts: string[] = [];
  if (names.length > 0) {
    const who =
      names.length === 1
        ? `${names[0]} in this project uses`
        : `${joinNames(names)} in this project use`;
    const it = names.length === 1 ? "it" : "them";
    parts.push(
      `${who} this device. OpenAVC pauses ${it} while the audit runs and ` +
        `reconnects ${it} when you finish.`,
    );
  }
  if (idle.length > 0) {
    const one = idle.length === 1;
    const uses = names.length > 0
      ? (one ? "uses it too" : "use it too")
      : (one ? "in this project uses this device" : "in this project use this device");
    parts.push(
      `${joinNames(idle)} ${uses} but ${one ? "is" : "are"} not running, so there is ` +
        "nothing to pause.",
    );
  }
  return parts.join(" ");
}

function joinNames(names: string[]): string {
  if (names.length <= 2) return names.join(" and ");
  return `${names.slice(0, -1).join(", ")}, and ${names[names.length - 1]}`;
}

/** SNMP communities typed in the options, one per comma or line. */
export function parseCommunities(text: string): string[] {
  const out: string[] = [];
  for (const part of text.split(/[,\n]/)) {
    const value = part.trim();
    if (value && value !== "public" && !out.includes(value)) out.push(value);
  }
  return out;
}

/** "3 KB", "1.2 MB": a file size for the recent-reports list. */
export function fileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** The current driver run: the last one. */
export function currentRun(session: AuditSessionState | null): AuditDriverRun | null {
  const runs = session?.runs ?? [];
  return runs.length > 0 ? runs[runs.length - 1] : null;
}

/** Bytes as a person reads them: the text with its control characters
 *  written out when it is text, otherwise the hex in pairs. */
export function displayBytes(text: string, hex: string): string {
  const printable = [...text].every((c) => {
    const code = c.charCodeAt(0);
    return (code >= 0x20 && code < 0x7f) || c === "\r" || c === "\n" || c === "\t";
  });
  if (printable && text.length > 0) {
    return `"${text.replace(/\r/g, "\\r").replace(/\n/g, "\\n").replace(/\t/g, "\\t")}"`;
  }
  return (hex.match(/.{1,2}/g) ?? []).join(" ");
}

/** One traffic entry as a row reads it. A file a command took or handed
 *  back is never recorded: one entry names it, and what moved in its
 *  direction while it ran is kept as a size. A web request says what was
 *  asked, and its answer what came of it. */
export function trafficEntryText(entry: {
  channel: string;
  direction: string;
  text: string;
  hex: string;
  meta?: Record<string, unknown>;
}): string {
  const meta = entry.meta ?? {};
  if (entry.channel === "file") return fileEntryText(entry.direction, meta);
  if (typeof meta.withheld === "number") {
    return `${describeSize(meta.withheld)}, not recorded while a file command ran`;
  }
  const body = displayBytes(entry.text, entry.hex);
  if (typeof meta.method !== "string") return body;
  const head = webEntryHead(entry.direction, meta);
  return body ? `${head}, body ${body}` : head;
}

function fileEntryText(direction: string, meta: Record<string, unknown>): string {
  const size = typeof meta.size === "number" ? `, ${describeSize(meta.size)}` : "";
  const moved = direction === "tx" ? "sent" : "received";
  return `file ${String(meta.file ?? "")}${size} ${moved} for ${String(meta.command ?? "a command")}`;
}

/** A web request, or what came of it, in the report's words. */
function webEntryHead(direction: string, meta: Record<string, unknown>): string {
  const request = `${String(meta.method)} ${String(meta.target ?? "")}`.trim();
  if (direction === "tx") return request;
  if (meta.error) return `${request} failed: ${String(meta.error)}`;
  const answer = [meta.status, meta.reason].filter(Boolean).join(" ");
  return `${answer} for ${request}`;
}

/** The preview's stages, in the order connecting sends them. */
export const PREVIEW_STAGES: readonly AuditPreviewStage[] = [
  "connect_check",
  "sign_in",
  "start_up",
  "poll",
  "keep_alive",
];

/** What each preview stage is called on screen. */
export function previewStageLabel(
  stage: AuditPreviewStage,
  pollInterval: number,
  keepAliveInterval: number,
): string {
  if (stage === "connect_check") return "Connection check";
  if (stage === "sign_in") return "Sign in";
  if (stage === "start_up") return "Start-up steps";
  if (stage === "poll") {
    return pollInterval > 0 ? `Status polling, every ${seconds(pollInterval)}` : "Status polling";
  }
  return keepAliveInterval > 0
    ? `Keep-alive check, every ${seconds(keepAliveInterval)}`
    : "Keep-alive check";
}

/** A previewed HTTP request as lines: the request, each header, the body. */
export function previewRequestLines(step: Extract<AuditPreviewStep, { kind: "request" }>): string[] {
  const headers = Object.entries(step.headers ?? {}).map(([name, value]) => `${name}: ${value}`);
  return [`${step.method} ${step.target}`, ...headers, ...(step.body ? [step.body] : [])];
}

function seconds(n: number): string {
  const rounded = Math.round(n * 10) / 10;
  return rounded === 1 ? "second" : `${rounded} seconds`;
}

/** One line of the on-screen summary. */
export interface SummaryLine {
  label: string;
  value: string;
}

// Status values that hold the device's own name (report.py _READ_IDENTITY).
const READ_NAME_KEYS = ["device_name", "speaker_name", "system_name"];

/** The name the device gave the first driver that read one, from that run's
 *  last attempt that connected (report.py _driver_read_identity), or null. */
function driverReadName(drivers: AuditReportDriver[]): string | null {
  for (const section of drivers) {
    const connected = (section.attempts ?? []).filter((a) => a.connected_at);
    const last = connected[connected.length - 1];
    if (!last) continue;
    const values = new Map<string, unknown>();
    for (const v of last.status_table?.variables ?? []) {
      if (v.reported && v.value !== null && v.value !== undefined && v.value !== "") {
        values.set(v.name, v.value);
      }
    }
    const key = READ_NAME_KEYS.find((k) => values.has(k));
    if (key) return String(values.get(key));
  }
  return null;
}

/** What the device announced, and answered the WS-Discovery question with,
 *  in the order the summary names them. */
function announcementsHeard(fp: AuditReport["footprint"]): string {
  const services = fp.mdns?.services.length ?? 0;
  const heard = [
    services > 0 ? `mDNS (${services} service${services === 1 ? "" : "s"})` : "",
    fp.ssdp ? "SSDP" : "",
    fp.amx_ddp ? "AMX DDP" : "",
    fp.ws_discovery ? "WS-Discovery" : "",
  ].filter(Boolean);
  return heard.length > 0 ? heard.join(", ") : "None heard";
}

/**
 * The on-screen summary of a report, in the order the report reads: what the
 * device is, how it answered, what it announced. Lines with nothing to say
 * are left out.
 */
export function summaryLines(report: AuditReport): SummaryLine[] {
  const lines: SummaryLine[] = [];
  const reported = report.device.reported;
  const entered = report.device.entered;
  // What the person said the device is, else what it reported.
  const identity =
    [entered?.manufacturer, entered?.model].filter(Boolean).join(" ") ||
    [reported.manufacturer, reported.model].filter(Boolean).join(" ");
  if (identity) lines.push({ label: "Device", value: identity });
  const firmware = entered?.firmware || reported.firmware;
  if (firmware) lines.push({ label: "Firmware", value: firmware });
  // The device's own name as the driver read it beats a name the network
  // check heard, which can be an id (an mDNS instance name). summary.html's
  // Name row says the same (report.py render_summary).
  const readName = driverReadName(report.drivers ?? []);
  if (readName) {
    const heard = reported.device_name;
    const where = report.device.reported_sources?.device_name;
    const also =
      heard && heard.trim().toLowerCase() !== readName.trim().toLowerCase()
        ? `; ${heard}${where ? ` from ${where}` : ""}`
        : "";
    lines.push({ label: "Name", value: `${readName} (as the driver read it${also})` });
  } else if (reported.device_name) {
    lines.push({ label: "Name", value: reported.device_name });
  }

  const target = report.target;
  lines.push({
    label: "Address",
    value: target.ip && target.ip !== target.address ? `${target.address} (${target.ip})` : target.address,
  });
  const fp = report.footprint;
  if (fp.mac?.address) lines.push({ label: "MAC address", value: fp.mac.address });

  const ping = fp.ping?.result;
  if (ping) {
    lines.push({
      label: "Ping",
      value: ping === "alive" ? "Answers" : ping === "timeout" ? "No answer" : "Could not be sent",
    });
  }
  const ports = fp.ports;
  if (ports) {
    lines.push({
      label: "Open ports",
      value:
        ports.open.length > 0
          ? ports.open.join(", ") +
            (ports.from_announcements?.length
              ? ` (${ports.from_announcements.join(", ")} named in the device's own announcement)`
              : "")
          : `None of the ${ports.checked} checked`,
    });
  }
  const pages = Object.entries(fp.web ?? {}).map(([port, page]) => {
    const text = `${port}: ${webPageText(page)}`;
    return page.followed ? `${text}, then ${urlPath(page.followed.url)}: ${webPageText(page.followed)}` : text;
  });
  if (pages.length > 0) lines.push({ label: "Web pages", value: pages.join("; ") });

  lines.push({ label: "Announcements", value: announcementsHeard(fp) });

  if (fp.snmp) {
    const descr = fp.snmp.values?.sysDescr;
    lines.push({
      label: "SNMP",
      value: fp.snmp.answered ? descr || "Answers" : "No answer",
    });
  }
  lines.push(...driverLines(report.drivers ?? []));
  return lines;
}

/** One web page as the summary says it: its answer, title and sign-in. */
function webPageText(page: AuditWebPage): string {
  const bits = [page.status_line || page.error || "no answer"];
  if (page.title) bits.push(`"${page.title}"`);
  if (page.www_authenticate) bits.push("asks for sign-in");
  return bits.join(", ");
}

/** The path of a page's URL ("/www/index.html"), or the URL as given. */
function urlPath(url: string | undefined): string {
  try {
    return new URL(url ?? "").pathname;
  } catch {
    return url ?? "";
  }
}

/** The summary's lines for each driver tested: which one, whether it
 *  connected, how many status values it reported, what it did not understand.
 *  With several drivers each line names its driver. */
export function driverLines(drivers: AuditReportDriver[]): SummaryLine[] {
  const lines: SummaryLine[] = [];
  const tested = drivers.filter((d) => d.attempts.length > 0);
  const several = tested.length > 1;
  tested.forEach((d, i) => {
    const outageNames: Record<string, string> = { power_cycle: "Power cycle", cable_pull: "Cable pull" };
    const suffix = several ? ` (${i + 1})` : "";
    const name = [d.driver.name, d.driver.version].filter(Boolean).join(" ");
    lines.push({
      label: `Driver${suffix}`,
      value: d.driver.modified ? `${name}, a modified copy` : name,
    });
    const last = d.attempts[d.attempts.length - 1];
    let connected: string;
    if (last.connected_at) {
      connected = `Yes, ${(last.connected_at - last.started_at).toFixed(1)} s after starting`;
    } else {
      const reason = last.offline?.detail || last.offline?.code || last.error;
      connected = reason ? `No: ${reason}` : "No";
    }
    lines.push({ label: `Connected${suffix}`, value: connected });
    // A device that never answers can still show values: the driver's own
    // bookkeeping. So say what came back, and whose the values are.
    const silent = !last.traffic.not_captured && last.connected_at && last.traffic.received === 0;
    if (last.traffic.not_captured) {
      lines.push({
        label: `Traffic${suffix}`,
        value: "Not captured: the driver manages its own connection",
      });
    } else if (last.connected_at) {
      lines.push({
        label: `Replies${suffix}`,
        value: silent
          ? `None: the device sent nothing back to ${plural(last.traffic.sent, "message", "messages")}`
          : `${last.traffic.received} received for ` +
            `${last.traffic.sent} sent`,
      });
    }
    lines.push({
      label: `Status values${suffix}`,
      value:
        `${last.reported} of ${last.declared} reported` +
        (last.set_by_driver ? `, ${last.set_by_driver} more set by the driver itself` : ""),
    });
    if (last.drops > 0) {
      lines.push({
        label: `Dropped while listening${suffix}`,
        value:
          `${plural(last.drops, "time", "times")}, reconnected ${plural(last.reconnects, "time", "times")}`,
      });
    }
    if ((last.later_drops ?? 0) > 0) {
      lines.push({
        label: `Dropped after listening${suffix}`,
        value:
          `${plural(last.later_drops ?? 0, "time", "times")}, reconnected ${plural(last.later_reconnects ?? 0, "time", "times")}`,
      });
    }
    const unmatched = last.contract.counts.unmatched_response ?? 0;
    if (unmatched > 0) {
      lines.push({
        label: `Unmatched replies${suffix}`,
        value: `${unmatched} matched none of the driver's rules`,
      });
    }
    const written = d.settings?.trials ?? [];
    if (written.length > 0) {
      const readBack = written.filter((t) => "confirmed" in t.write && t.write.confirmed).length;
      const back = written.filter((t) => t.restore?.confirmed).length;
      lines.push({
        label: `Settings written${suffix}`,
        value: `${written.length} (${readBack} read back, ${back} put back)`,
      });
    }
    const trials = d.commands?.trials ?? [];
    if (trials.length > 0) {
      const refused = trials.filter((t) => t.error).length;
      const different = new Set(trials.map((t) => t.command)).size;
      lines.push({
        label: `Commands sent${suffix}`,
        value:
          String(trials.length) +
          (different < trials.length ? `, ${different} different` : "") +
          (refused > 0 ? `, ${refused} not accepted` : ""),
      });
      const silent = [...new Set(trials.filter((t) => t.sent_nothing).map((t) => t.label))];
      if (silent.length > 0) {
        lines.push({
          label: `Sent nothing${suffix}`,
          value: `${silent.join(", ")}: the driver said it succeeded, but nothing was sent`,
        });
      }
      const { left, first } = splitChanged(d.commands?.changed ?? []);
      if (left.length > 0) {
        lines.push({
          label: `Values changed${suffix}`,
          value: left.map((c) => c.label).join(", "),
        });
      }
      if (first.length > 0) {
        lines.push({
          label: `Values first reported${suffix}`,
          value: first.map((c) => c.label).join(", "),
        });
      }
      const answered = answerCounts(trials);
      if (answered) {
        lines.push({ label: `Did it happen${suffix}`, value: answered + readBackNote(trials) });
      }
      for (const t of trials) {
        const r = t.restart;
        if (!r || r.back_after === null) continue;
        lines.push({
          label: `Restart${suffix}`,
          value:
            `${t.label}: back ${r.back_after} s after the command ` +
            `(the driver says up to ${r.declared_seconds} s)`,
        });
      }
    }
    for (const o of d.outages ?? []) {
      if (!o.summary) continue;
      lines.push({ label: `${outageNames[o.kind] ?? o.kind}${suffix}`, value: o.summary });
    }
    const confidence = d.suggested_confidence;
    if (confidence) {
      lines.push({
        label: `Suggested confidence${suffix}`,
        value: confidence.level ? CONFIDENCE_WORDS[confidence.level] : "Not enough to suggest one",
      });
      const missing = confidence.reasons.filter((r) => !r.held).map((r) => r.text);
      if (missing.length > 0) {
        lines.push({ label: `Why not full support${suffix}`, value: missing.join(" ") });
      }
    }
  });
  return lines;
}

/** The drivers a verdict lists, in the server's order (the one it matched,
 *  then its candidates, then every other driver a signal points at), each
 *  with the signals that point at it. */
export function verdictDrivers(
  verdict: Pick<AuditVerdict, "drivers" | "explanation">,
): { id: string; name: string; signals: DiscoveryEvidence[] }[] {
  const pointed = new Set(Object.keys(verdict.explanation.drivers));
  return Object.entries(verdict.drivers)
    .filter(([id]) => pointed.has(id))
    .map(([id, d]) => ({
      id,
      name: d.name || id,
      signals: verdict.explanation.signals.filter((s) => s.drivers.includes(id)).map((s) => s.evidence),
    }));
}

/** The names of the drivers one evidence record points at, as the verdict's
 *  explanation lists them; null for a record the explanation does not list. */
export function signalDrivers(
  verdict: Pick<AuditVerdict, "drivers" | "explanation">,
  evidence: DiscoveryEvidence,
): string[] | null {
  const hit = verdict.explanation.signals.find((s) => s.evidence.source === evidence.source);
  if (!hit) return null;
  return hit.drivers.map((id) => verdict.drivers[id]?.name || id);
}

/** What pressing Send on this command should say first, or "" to send at
 *  once: the driver's own confirmation, and a restart warning. */
export function sendWarning(command: AuditCommandInfo): string {
  const parts: string[] = [];
  if (command.confirm) parts.push(command.confirm);
  if (command.restarts_device_for > 0) {
    parts.push(
      `This command restarts the device: the driver says it is off the network for up to ` +
        `${command.restarts_device_for} seconds. The audit times how long it takes to come back.`,
    );
  }
  return parts.join(" ");
}

/** How many of the values a command moved its sentence names (the server's
 *  ``MOVED_IN_SENTENCE`` in openavc/audit/commands.py); past that the step
 *  lists them all. */
export const MOVED_IN_SENTENCE = 3;

/** What a command's window saw, split: the values it moved, and the ones
 *  that were already changing before it was sent (a meter, a clock). */
export function movedParts(trial: AuditCommandTrial): {
  moved: AuditMovedValue[];
  moving: AuditMovedValue[];
  wentBack: AuditMovedValue[];
} {
  const all = trial.moved ?? [];
  return {
    moved: all.filter((m) => !m.already_moving && !m.went_back),
    moving: all.filter((m) => m.already_moving),
    wentBack: all.filter((m) => !m.already_moving && m.went_back),
  };
}

/** A value a command moved, as a line reads it: "Mute: No to Yes". */
export function movedText(m: AuditMovedValue): string {
  const show = (v: unknown) => spokenValue(v, "not reported");
  return `${m.label}: ${show(m.first)} to ${show(m.last)}`;
}

/** A value that kept changing, as a line reads it: "AC Line Voltage (7 times)". */
export function movingText(m: AuditMovedValue): string {
  return m.times > 1 ? `${m.label} (${m.times} times)` : m.label;
}

/** How many of the commands the person did not answer Yes to were confirmed
 *  by the device itself: every value the command sets read back, or a status
 *  query's value came back (confidence.py `_command_confirmed`). Without it, a
 *  "could not tell" sits beside a suggested Full support unexplained. */
function readBackNote(trials: AuditCommandTrial[]): string {
  const unsure = trials.filter((t) => t.answer && t.answer.answer !== "yes");
  const read = unsure.filter(
    (t) =>
      (t.effects.length > 0 &&
        t.effects.every((e) => e.outcome === "confirmed" || e.outcome === "already")) ||
      t.query?.outcome === "reported",
  ).length;
  if (read === 0) return "";
  if (read === unsure.length) {
    return read === 1 ? "; the device read back what it set" : "; the device read back what each one set";
  }
  return `; the device read back what ${read} of them set`;
}

/** The buttons of "Did it happen?", in order. */
export const ANSWER_CHOICES: { key: AuditCommandAnswer; label: string }[] = [
  { key: "yes", label: "Yes" },
  { key: "no", label: "No" },
  { key: "partly", label: "Partly" },
  { key: "cant_tell", label: "Can't tell from here" },
];

/** The person's answers across the commands: "2 yes, 1 no", or "" when
 *  none was given. */
export function answerCounts(trials: AuditCommandTrial[]): string {
  const words: Record<AuditCommandAnswer, string> = {
    yes: "yes", no: "no", partly: "partly", cant_tell: "could not tell",
  };
  const counts = new Map<AuditCommandAnswer, number>();
  for (const t of trials) {
    if (t.answer) counts.set(t.answer.answer, (counts.get(t.answer.answer) ?? 0) + 1);
  }
  return ANSWER_CHOICES.filter((c) => counts.has(c.key))
    .map((c) => `${counts.get(c.key)} ${words[c.key]}`)
    .join(", ");
}

/** The seconds from `from` to `to` (or now), one decimal, or null. */
export function secondsBetween(from: number | null, to: number | null): number | null {
  if (from === null || to === null) return null;
  return Math.round((to - from) * 10) / 10;
}

/** Whole seconds elapsed on a running clock: never below zero, since the
 *  page's clock and the server's times are read at different moments. */
function elapsed(from: number, now: number): number {
  return Math.max(0, Math.floor(now - from));
}

/** A measured span as the step writes it: "12.0 s". */
function measured(seconds: number): string {
  return `${seconds.toFixed(1)} s`;
}

/** Whole seconds until the test ends on its own, or null before it knows. */
function endsIn(o: AuditOutage, now: number): number | null {
  return o.ends_at === null ? null : Math.max(0, Math.ceil(o.ends_at - now));
}

/** Whether the driver checks on its own that the device is still there: a
 *  liveness probe, the silence check on its polls, or polls that fail when
 *  nothing answers them. */
function checksOnItsOwn(o: AuditOutage): boolean {
  return o.watch.liveness_probe || o.watch.silence_check || o.watch.failed_polls > 0;
}

/** "1 poll" or "N polls". */
function pollCount(polls: number): string {
  return polls === 1 ? "1 poll" : `${polls} polls`;
}

/** How the driver notices, and the longest that takes. */
function checkText(o: AuditOutage): string {
  const within = Math.ceil(o.watch.notice_within);
  if (o.watch.liveness_probe) {
    return `This driver checks every ${o.watch.probe_every} s, so it can take up to ${within} s.`;
  }
  const after = o.watch.silence_check
    ? `${pollCount(o.watch.silence_polls)} with no reply`
    : `${o.watch.failed_polls === 1 ? "1 failed poll" : `${o.watch.failed_polls} failed polls`}`;
  return `This driver polls every ${o.watch.poll_interval} s and notices after ${after}, ` +
    `so it can take up to ${within} s.`;
}

/** A power cycle whose driver notices on its own, and has not yet: the
 *  person waits for it before turning the device back on. */
function awaitingCheck(o: AuditOutage): boolean {
  return (
    o.kind === "power_cycle" && checksOnItsOwn(o)
    && o.noticed_at === null && o.not_noticed_at === null
  );
}

/** What to do now, while a test runs. */
export function outageNowText(o: AuditOutage, now: number): string {
  const gone = o.off_at !== null || o.unreachable_at !== null;
  const back = o.on_at !== null || o.reachable_at !== null;
  const cable = o.kind === "cable_pull";
  if (!gone) {
    return cable
      ? "Now unplug the network cable, and press I unplugged it as you do."
      : "Now turn the device off, and press I turned it off as you do.";
  }
  if (!back) {
    if (awaitingCheck(o)) {
      return `Leave it off until OpenAVC notices it is gone. ${checkText(o)} The table below shows it.`;
    }
    if (!cable) {
      return o.noticed_at !== null
        ? "Now turn it back on and press I turned it back on."
        : "Leave it off for about 10 seconds, then turn it back on and press I turned it back on.";
    }
    if (o.noticed_at === null && o.not_noticed_at === null) {
      const minutes = Math.round(o.notice_ceiling_seconds / 60) || 1;
      return checksOnItsOwn(o)
        ? `Leave it unplugged until OpenAVC notices it is gone. ${checkText(o)} The table below shows it.`
        : `Leave it unplugged until OpenAVC notices it is gone, up to ${minutes} minutes. This ` +
            `driver does not check on its own whether the device is still there, so OpenAVC may ` +
            `not notice at all. The table below shows it.`;
    }
    return "Now plug the cable back in and press I plugged it back in.";
  }
  const left = endsIn(o, now);
  if (o.reconnected_at === null) {
    return o.noticed_at === null && left !== null
      ? `OpenAVC has not noticed the device went away. The test ends in ${left} s.`
      : "Waiting for the driver to reconnect.";
  }
  if (o.dropped_again_at !== null && o.reconnected_again_at === null) {
    return "The connection dropped again. Waiting for the driver to reconnect.";
  }
  return left !== null
    ? `Watching the status values come back. The test ends on its own in ${left} s.`
    : "Watching the status values come back. The test ends on its own.";
}

/** The mark the person should press next: "off", "on", or none. */
export function outageNextMark(o: AuditOutage): "off" | "on" | "" {
  if (o.off_at === null && o.unreachable_at === null) return "off";
  if (o.on_at !== null) return "";
  if (o.kind === "cable_pull" && o.noticed_at === null && o.not_noticed_at === null && o.reachable_at === null) {
    return "";
  }
  if (awaitingCheck(o) && o.reachable_at === null) return "";
  return "on";
}

/** Where a power or cable test stands, one line per clock, as the step shows it. */
export function outageProgress(o: AuditOutage, now: number): { label: string; value: string }[] {
  const lines: { label: string; value: string }[] = [];
  const gone = o.unreachable_at ?? o.off_at;
  const back = o.reachable_at ?? o.on_at;
  const offWord = o.kind === "power_cycle" ? "Turned off" : "Cable out";
  const onWord = o.kind === "power_cycle" ? "Turned back on" : "Cable back in";
  if (o.ping.used) {
    lines.push({
      label: "Answers ping",
      value: o.unreachable_at === null
        ? "yes"
        : o.reachable_at === null
          ? `no, for ${elapsed(o.unreachable_at, now)} s`
          : `yes again, after ${measured(o.reachable_at - o.unreachable_at)} without an answer`,
    });
  }
  if (o.off_at !== null) lines.push({ label: offWord, value: "yes" });
  if (o.noticed_at !== null) {
    const after = secondsBetween(gone, o.noticed_at);
    const why = (o.reason?.detail || o.reason?.code || "").replace(/\.$/, "");
    lines.push({
      label: "OpenAVC noticed",
      value: `${after !== null ? `${measured(Math.max(0, after))} after it went away` : "yes"}${why ? ` (${why})` : ""}`,
    });
  } else if (o.not_noticed_at !== null) {
    lines.push({
      label: "OpenAVC noticed",
      value: `not within ${Math.round(o.notice_ceiling_seconds / 60) || 1} minutes`,
    });
  } else if (gone !== null && o.status === "running") {
    const waited = elapsed(gone, now);
    const left = Math.max(0, Math.ceil(o.notice_ceiling_seconds - waited));
    lines.push({ label: "OpenAVC noticed", value: `not yet (${waited} s so far, ${left} s left)` });
  }
  if (o.on_at !== null) {
    const away = o.off_at !== null ? o.on_at - o.off_at : null;
    const how = o.kind === "power_cycle" ? "off" : "out";
    lines.push({
      label: onWord,
      value: away !== null && away >= 0 ? `yes, after ${measured(away)} ${how}` : "yes",
    });
  }
  if (o.reconnected_at !== null) {
    const after = secondsBetween(back, o.reconnected_at);
    lines.push({
      label: "Driver reconnected",
      value: after !== null && after >= 0 ? `${measured(after)} after the device was back` : "yes",
    });
    if (o.dropped_again_at !== null) {
      lines.push({
        label: "Dropped again",
        value: `${measured(o.dropped_again_at - o.reconnected_at)} after reconnecting`,
      });
      lines.push({
        label: "Reconnected again",
        value: o.reconnected_again_at !== null
          ? `${measured(o.reconnected_again_at - o.dropped_again_at)} later`
          : o.status === "running" ? "not yet" : "no",
      });
    }
    const again = o.repopulated.reported_again.length;
    const total = again + o.repopulated.not_reported_again.length;
    if (total > 0) lines.push({ label: "Values reported again", value: `${again} of ${total}` });
  }
  if (o.announcements.length > 0) {
    lines.push({ label: "Announcements heard", value: String(o.announcements.length) });
  }
  return lines;
}
