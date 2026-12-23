import type { TriggerConfig, DeviceConfig, MacroConfig } from "../../api/types";
import { quotedValueText } from "../shared/booleanWords";
import { ANY_CHANGE, type Operator } from "../../api/conditionOperators.gen";
import { knownOperator, writtenOperator } from "../../api/conditionEval";
import type { OperatorWords } from "./operatorChoices";
import { describeCron } from "./cronWords";

export interface TriggerTypeInfo {
  type: string;
  label: string;
  description: string;
  color: string;
  icon: string; // lucide icon name
  summary: (trigger: TriggerConfig, devices: DeviceConfig[], macros: MacroConfig[]) => string;
  defaults: () => Partial<TriggerConfig>;
}

export const TRIGGER_TYPES: TriggerTypeInfo[] = [
  {
    type: "schedule",
    label: "Schedule",
    description: "Run this macro on a time schedule",
    color: "#6366f1",
    icon: "Clock",
    summary: (t) => {
      if (t.cron) return describeCron(t.cron);
      return "No schedule set";
    },
    defaults: () => ({
      type: "schedule",
      enabled: true,
      cron: "",
      delay_seconds: 0,
      debounce_seconds: 0,
      cooldown_seconds: 0,
      overlap: "skip",
      conditions: [],
    }),
  },
  {
    type: "state_change",
    label: "State Change",
    description: "Run when a variable or device state changes",
    color: "#10b981",
    icon: "Activity",
    summary: (t) => {
      const key = t.state_key ?? "?";
      const op = writtenOperator(t.state_operator, "state_trigger");
      const named = knownOperator(op);
      if (op === ANY_CHANGE) return `${key} changes`;
      if (named === "truthy") return `${key} becomes truthy`;
      if (named === "falsy") return `${key} becomes falsy`;
      return `${key} ${named === null ? String(op) : OPERATOR_LABELS[named]} ${quotedValueText(t.state_value ?? "")}`;
    },
    defaults: () => ({
      type: "state_change",
      enabled: true,
      state_key: "",
      state_operator: ANY_CHANGE,
      delay_seconds: 0,
      debounce_seconds: 0,
      cooldown_seconds: 0,
      overlap: "skip",
      conditions: [],
    }),
  },
  {
    type: "event",
    label: "Event",
    description: "Run when a system event fires",
    color: "#f59e0b",
    icon: "Zap",
    summary: (t) => t.event_pattern ?? "No event set",
    defaults: () => ({
      type: "event",
      enabled: true,
      event_pattern: "",
      delay_seconds: 0,
      debounce_seconds: 0,
      cooldown_seconds: 0,
      overlap: "skip",
      conditions: [],
    }),
  },
  {
    type: "startup",
    label: "Startup",
    description: "Run when the system starts up",
    color: "#8b5cf6",
    icon: "Power",
    summary: (t) => {
      const delay = t.delay_seconds ?? 0;
      if (delay > 0) return `After ${delay}s startup delay`;
      return "On system start";
    },
    defaults: () => ({
      type: "startup",
      enabled: true,
      delay_seconds: 5,
      cooldown_seconds: 0,
      overlap: "skip",
      conditions: [],
    }),
  },
];

export function getTriggerType(type: string): TriggerTypeInfo | undefined {
  return TRIGGER_TYPES.find((t) => t.type === type);
}

/** How a trigger summary writes each operator. */
export const OPERATOR_LABELS: Readonly<Record<Operator, string>> = {
  eq: "=",
  ne: "!=",
  gt: ">",
  lt: "<",
  gte: ">=",
  lte: "<=",
  truthy: "is truthy",
  falsy: "is falsy",
};

/** A State Change trigger's operator picker's words (operatorChoices.ts
 *  lists the runtime's operators in its order). */
export const STATE_OPERATOR_WORDS: OperatorWords = {
  [ANY_CHANGE]: "Changes (any value)",
  eq: "Equals",
  ne: "Not Equals",
  gt: "Greater Than",
  lt: "Less Than",
  gte: "Greater or Equal",
  lte: "Less or Equal",
  truthy: "Becomes Truthy",
  falsy: "Becomes Falsy",
};

/** A trigger guard's operator picker's words. */
export const CONDITION_OPERATOR_WORDS: OperatorWords = {
  eq: "Equals",
  ne: "Not Equals",
  gt: "Greater Than",
  lt: "Less Than",
  gte: "Greater or Equal",
  lte: "Less or Equal",
  truthy: "Is Truthy",
  falsy: "Is Falsy",
};

// --- Cron presets ---

export interface CronPreset {
  label: string;
  make: (hour: number, minute: number) => string;
}

export const CRON_PRESETS: CronPreset[] = [
  { label: "Every day at...", make: (h, m) => `${m} ${h} * * *` },
  { label: "Weekdays at...", make: (h, m) => `${m} ${h} * * 1-5` },
  { label: "Weekends at...", make: (h, m) => `${m} ${h} * * 0,6` },
  { label: "Every hour", make: () => "0 * * * *" },
  { label: "Custom", make: () => "" },
];

/** The schedule editor's common examples, each a cron the scheduler runs. */
export const CRON_EXAMPLES = [
  { label: "Every weekday at 8:00 AM", cron: "0 8 * * 1-5" },
  { label: "Every weekday at 6:00 PM", cron: "0 18 * * 1-5" },
  { label: "Every day at midnight", cron: "0 0 * * *" },
  { label: "Every hour", cron: "0 * * * *" },
  { label: "Every 15 minutes during business hours", cron: "*/15 8-17 * * 1-5" },
  { label: "Every 30 minutes", cron: "*/30 * * * *" },
  { label: "First day of every month at 9:00 AM", cron: "0 9 1 * *" },
  { label: "First Monday of month at 8:00 AM", cron: "0 8 * * 1#1" },
  { label: "Weekends at noon", cron: "0 12 * * 0,6" },
];

// Read a cron field as a plain integer, falling back when the field is
// anything else (`*`, a step like */15, a range like 8-17, a list).
// parseInt alone is wrong here: parseInt('*/15') is NaN and parseInt('8-17')
// silently truncates to 8, and both used to flow into rebuilt cron strings.
export function cronFieldInt(field: string | undefined, fallback: number): number {
  if (field === undefined || !/^\d+$/.test(field)) return fallback;
  return parseInt(field, 10);
}

/** The preset that makes exactly this cron, else Custom (the last preset).
 *  A preset is shown only for a cron it rebuilds as it was, so changing its
 *  time never drops a day of the month, a month or a step. */
export function detectCronPreset(cron: string): number {
  const custom = CRON_PRESETS.length - 1;
  if (!cron) return custom;
  const parts = cron.split(/\s+/);
  const hour = cronFieldInt(parts[1], 18);
  const minute = cronFieldInt(parts[0], 0);
  const i = CRON_PRESETS.findIndex((p, idx) => idx !== custom && p.make(hour, minute) === cron);
  return i >= 0 ? i : custom;
}

const DOW_ITEM = /^(\d)(?:-(\d))?$/;
const ANY_DAY = new Set(["*", "?"]);

/** The weekdays (Sun=0) a weekday field lists as numbers, ranges and lists
 *  of them, or null for anything else (names, steps, nth weekdays). */
function listedWeekdays(dow: string): Set<number> | null {
  const days = new Set<number>();
  for (const part of dow.split(",")) {
    const m = DOW_ITEM.exec(part);
    if (!m) return null;
    const start = Number(m[1]);
    const end = Number(m[2] ?? m[1]);
    if (end < start || end > 7) return null;
    for (let d = start; d <= end; d++) days.add(d % 7);
  }
  return days;
}

/** The weekdays (Sun=0) the day buttons show for a cron, or null when the
 *  buttons cannot rebuild it: not five fields, a day of the month set (a
 *  cron that sets both runs on either), or a weekday field other than
 *  numbers, ranges and lists of them. An empty cron has no days yet. */
export function getCronActiveDays(cron: string): Set<number> | null {
  if (!cron.trim()) return new Set();
  const parts = cron.split(/\s+/);
  if (parts.length !== 5) return null;
  const [, , dom, , dow] = parts;
  if (!ANY_DAY.has(dom)) return null;
  return ANY_DAY.has(dow) ? new Set([0, 1, 2, 3, 4, 5, 6]) : listedWeekdays(dow);
}

// Rebuild a cron with a new day-of-week list, preserving the minute, hour,
// day, and month fields VERBATIM — a stepped/range schedule like
// */15 8-17 * * 1-5 keeps its cadence when the user toggles a weekday.
// A cron without 5 fields falls back to a daily-at-18:00 base.
export function cronWithDays(cron: string, days: number[]): string {
  const parts = cron.split(/\s+/);
  const base = parts.length === 5 ? parts : ["0", "18", "*", "*", "*"];
  const dowStr = [...days].sort((a, b) => a - b).join(",");
  return `${base[0]} ${base[1]} ${base[2]} ${base[3]} ${dowStr}`;
}

/**
 * Which EVENT_CATEGORIES index lists this saved event pattern, so the editor
 * opens showing the category the trigger actually uses. Unknown patterns
 * (script events, wildcards, events of a since-deleted device/macro) land on
 * Custom, which displays the raw pattern; no pattern means a fresh trigger,
 * which keeps the Device Events default.
 */
export function detectEventCategory(
  pattern: string | undefined,
  devices: DeviceConfig[],
  macros: MacroConfig[],
): number {
  if (!pattern) return 0;
  for (let i = 0; i < EVENT_CATEGORIES.length; i++) {
    const cat = EVENT_CATEGORIES[i];
    if (cat.label === "Custom") continue;
    if (cat.options(devices, macros).some((o) => o.pattern === pattern)) return i;
  }
  return EVENT_CATEGORIES.findIndex((c) => c.label === "Custom");
}

export { isValidCron } from "./cronRule";
export { describeCron };

// --- Event categories ---

export interface EventOption {
  label: string;
  pattern: string;
}

export interface EventCategory {
  label: string;
  options: (devices: DeviceConfig[], macros: MacroConfig[]) => EventOption[];
}

export const EVENT_CATEGORIES: EventCategory[] = [
  {
    label: "Device Events",
    options: (devices) =>
      devices.flatMap((d) => [
        { label: `${d.name} Connected`, pattern: `device.connected.${d.id}` },
        { label: `${d.name} Disconnected`, pattern: `device.disconnected.${d.id}` },
        { label: `${d.name} Error`, pattern: `device.error.${d.id}` },
      ]),
  },
  {
    label: "Macro Events",
    options: (_, macros) =>
      macros.flatMap((m) => [
        { label: `${m.name} Completed`, pattern: `macro.completed.${m.id}` },
        { label: `${m.name} Error`, pattern: `macro.error.${m.id}` },
      ]),
  },
  {
    label: "System Events",
    options: () => [
      { label: "System Started", pattern: "system.started" },
      { label: "System Stopping", pattern: "system.stopping" },
      { label: "Project Reloaded", pattern: "system.project.reloaded" },
    ],
  },
  {
    label: "Control Events",
    options: () => [{ label: "Any control did not work", pattern: "ui.failed.*" }],
  },
  {
    label: "Custom",
    options: () => [],
  },
];

let _nextTrigId = 1;
export function generateTriggerId(): string {
  return `trg_${Date.now()}_${_nextTrigId++}`;
}

/**
 * A key for each trigger's card: its id, or, for a later trigger with an id
 * an earlier one in the list already has (the lint marks it), its id and its
 * place, so every card still draws. A trigger id has no dot, so neither form
 * can be another trigger's id.
 */
export function triggerCardKeys(triggers: TriggerConfig[]): string[] {
  const seen = new Set<string>();
  return triggers.map((t, i) => {
    const key = seen.has(t.id) ? `${t.id}.${i}` : t.id;
    seen.add(t.id);
    return key;
  });
}
