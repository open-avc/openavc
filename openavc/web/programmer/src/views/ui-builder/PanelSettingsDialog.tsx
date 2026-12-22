/**
 * Panel Settings: the project-wide settings the panel reads, in two tabs.
 * General holds its accent and font, the lock and idle behaviour, page
 * transitions and the entry animation; Automatic behavior what the panel does
 * on its own (AutomaticBehaviorTab.tsx), which can put an example in the
 * project stylesheet. All of it is one draft. Save hands the settings back,
 * with the stylesheet when that changed too, as one edit, and only when
 * something changed; Cancel, Escape or the backdrop ask before throwing a
 * changed draft away.
 *
 * Each choice is listed under the value the panel reads (panel.js). The range
 * each number takes, what the lock PIN may hold (the digits the panel's lock
 * screen takes, as many as it takes), and what a blank idle page, transition, entry animation or stagger shows, are the project
 * schema's, from its generated table (projectValues.gen.ts), so a box never
 * offers a value the save refuses. A blank accent or font shows what the panel draws for it, the
 * chosen theme's (`blankLook`), and saves as blank: the choice follows the
 * theme. The fonts offered are the Theme Studio's (`FONT_CHOICES`).
 */
import { useState, type CSSProperties, type ReactNode } from "react";
import { PROJECT_VALUES } from "../../api/projectValues.gen";
import type { ProjectConfig, UIPage, UISettings } from "../../api/types";
import { parseColor, rgbToHex6 } from "../../components/ui-builder/colorUtils";
import { FONT_CHOICES } from "../../components/ui-builder/quickAdjust";
import { ConfirmDialog } from "../../components/shared/ConfirmDialog";
import { Modal } from "../../components/shared/Modal";
import { NumericInput } from "../../components/shared/NumericInput";
import { AutomaticBehaviorTab } from "./AutomaticBehaviorTab";
import { blankLook, type BlankLook } from "./builderTheme";

type Choice = readonly [value: string, label: string];

/** Each setting's range and blank, as the project schema declares them. */
const SETTINGS = PROJECT_VALUES.UISettings;
const IDLE = SETTINGS.idle_timeout_seconds;
const DURATION = SETTINGS.page_transition_duration;
const STAGGER = SETTINGS.element_stagger_ms;
const PIN = SETTINGS.lock_code;

/** The lock PIN as the field keeps it while it is typed: the digits a PIN
 *  takes, as many as it holds. */
function typedPin(text: string): string {
  const kept = PIN.digits ? text.replace(/[^0-9]/g, "") : text;
  return kept.slice(0, PIN.max_length);
}

const TRANSITIONS: readonly Choice[] = [
  ["none", "None (instant)"],
  ["fade", "Fade"],
  ["slide-left", "Slide Left"],
  ["slide-right", "Slide Right"],
  ["slide-up", "Slide Up"],
  ["scale", "Scale"],
];

const ENTRIES: readonly Choice[] = [
  ["none", "None (instant)"],
  ["fade", "Fade In"],
  ["fade-up", "Fade Up"],
  ["scale", "Scale In"],
  ["stagger", "Stagger"],
];

const STAGGER_STYLES: readonly Choice[] = [
  ["fade", "Fade"],
  ["fade-up", "Fade Up"],
  ["scale", "Scale"],
];

const LABEL: CSSProperties = {
  display: "block",
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  marginBottom: "var(--space-xs)",
};
const FIELD: CSSProperties = { marginBottom: "var(--space-lg)" };
const INPUT: CSSProperties = { width: "100%" };
const HINT: CSSProperties = { fontSize: 11, color: "var(--text-muted)", marginTop: 2 };
const UNIT: CSSProperties = { fontSize: 11, color: "var(--text-muted)" };
const PICKER: CSSProperties = {
  width: 40,
  height: 32,
  padding: 0,
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  cursor: "pointer",
};

/** The name a font stack is shown by: its listed name, else its first family. */
function fontName(stack: string): string {
  const listed = FONT_CHOICES.find(([value]) => value === stack);
  if (listed) return listed[1];
  return stack.split(",")[0].trim().replace(/^['"]|['"]$/g, "");
}

/** The font choices: the theme's font (a blank setting) first, then the list,
 *  then a font the project sets that the list does not offer. */
function fontChoices(font: string, themeFont: string): Choice[] {
  const choices: Choice[] = [["", `Theme font (${fontName(themeFont)})`], ...FONT_CHOICES];
  if (font && !FONT_CHOICES.some(([value]) => value === font)) choices.push([font, fontName(font)]);
  return choices;
}

/** A colour as the colour picker takes it (#rrggbb); black for one it cannot read. */
function pickerColor(color: string): string {
  const parsed = parseColor(color);
  return parsed ? rgbToHex6(parsed) : "#000000";
}

/** What every group of fields is handed: the draft, and a change to it. */
interface DraftProps {
  draft: UISettings;
  patch: (p: Partial<UISettings>) => void;
}

/** A setting's row: its name, the control, and a line saying what it does. */
function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div style={FIELD}>
      <label style={LABEL}>{label}</label>
      {children}
      {hint && <div style={HINT}>{hint}</div>}
    </div>
  );
}

function Choices({ value, choices, onChange }: { value: string; choices: readonly Choice[]; onChange: (value: string) => void }) {
  return (
    <select value={value} onChange={(e) => onChange(e.target.value)} style={INPUT}>
      {choices.map(([v, text]) => (
        <option key={v} value={v}>{text}</option>
      ))}
    </select>
  );
}

/** A number box: the draft takes a number only once the box holds one. */
function NumberBox({ owner, value, range, unit, onChange }: {
  owner: string;
  value: number;
  range: { min: number; max?: number; step?: number };
  unit?: string;
  onChange: (value: number) => void;
}) {
  const box = (
    <NumericInput
      integer
      {...range}
      owner={owner}
      value={value}
      onCommit={(v) => {
        if (v !== undefined) onChange(v);
      }}
      style={unit ? { ...INPUT, width: 80 } : INPUT}
    />
  );
  if (!unit) return box;
  return (
    <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
      {box}
      <span style={UNIT}>{unit}</span>
    </div>
  );
}

/** How the panel looks: its accent colour and its font, each showing the
 *  theme's (`blank`) while the project leaves it blank. */
function LookFields({ draft, patch, blank }: DraftProps & { blank: BlankLook }) {
  return (
    <>
      <Field label="Accent Color" hint="Leave blank to use the theme's accent.">
        <div style={{ display: "flex", gap: "var(--space-sm)", alignItems: "center" }}>
          <input
            type="color"
            value={pickerColor(draft.accent_color || blank.accent)}
            onChange={(e) => patch({ accent_color: e.target.value })}
            style={PICKER}
          />
          <input
            value={draft.accent_color}
            onChange={(e) => patch({ accent_color: e.target.value })}
            placeholder={blank.accent}
            style={{ flex: 1 }}
          />
        </div>
      </Field>
      <Field label="Font Family">
        <Choices
          value={draft.font_family}
          choices={fontChoices(draft.font_family, blank.font)}
          onChange={(font_family) => patch({ font_family })}
        />
      </Field>
    </>
  );
}

/** How the panel locks and idles. */
function LockAndIdleFields({ draft, patch, pages }: DraftProps & { pages: UIPage[] }) {
  const pageChoices = pages.map((p): Choice => [p.id, `${p.name} (${p.id})`]);
  return (
    <>
      <Field
        label="Lock Code (PIN)"
        hint={`A PIN of up to ${PIN.max_length} digits to lock the touch panel. Leave empty to disable.`}
      >
        <input
          value={draft.lock_code}
          onChange={(e) => patch({ lock_code: typedPin(e.target.value) })}
          placeholder="Leave empty for no lock"
          style={INPUT}
        />
      </Field>
      <Field label="Idle Timeout (seconds)" hint={`Return to idle page after this many seconds of inactivity, up to ${IDLE.max} (one day). 0 = disabled.`}>
        <NumberBox
          owner="panel-settings/idle_timeout_seconds"
          value={draft.idle_timeout_seconds}
          range={{ min: IDLE.min, max: IDLE.max }}
          onChange={(idle_timeout_seconds) => patch({ idle_timeout_seconds })}
        />
      </Field>
      <Field label="Idle Page">
        <Choices
          value={draft.idle_page || SETTINGS.idle_page.default}
          choices={pageChoices}
          onChange={(idle_page) => patch({ idle_page })}
        />
      </Field>
    </>
  );
}

/** How the panel moves: between pages, and as a page's controls appear. */
function MotionFields({ draft, patch }: DraftProps) {
  const transition = draft.page_transition || SETTINGS.page_transition.default;
  const entry = draft.element_entry || SETTINGS.element_entry.default;
  const stagger = entry === "stagger";
  return (
    <>
      <Field label="Page Transition">
        <Choices value={transition} choices={TRANSITIONS} onChange={(page_transition) => patch({ page_transition })} />
      </Field>
      {transition !== "none" && (
        <Field label="Transition Duration">
          <NumberBox
            owner="panel-settings/page_transition_duration"
            value={draft.page_transition_duration || DURATION.default}
            range={{ min: DURATION.min, max: DURATION.max, step: 50 }}
            unit="ms"
            onChange={(page_transition_duration) => patch({ page_transition_duration })}
          />
        </Field>
      )}
      <Field label="Element Entry Animation">
        <Choices value={entry} choices={ENTRIES} onChange={(element_entry) => patch({ element_entry })} />
      </Field>
      {stagger && (
        <Field label="Stagger Style" hint="How each element animates in as the stagger sweeps across the page.">
          <Choices
            value={draft.element_stagger_style || SETTINGS.element_stagger_style.default}
            choices={STAGGER_STYLES}
            onChange={(element_stagger_style) => patch({ element_stagger_style })}
          />
        </Field>
      )}
      {stagger && (
        <Field label="Stagger Delay">
          <NumberBox
            owner="panel-settings/element_stagger_ms"
            value={draft.element_stagger_ms || STAGGER.default}
            range={{ min: STAGGER.min, max: STAGGER.max, step: 10 }}
            unit="ms per element"
            onChange={(element_stagger_ms) => patch({ element_stagger_ms })}
          />
        </Field>
      )}
    </>
  );
}

function DialogButtons({ dirty, onCancel, onSave }: { dirty: boolean; onCancel: () => void; onSave: () => void }) {
  return (
    <div style={{ display: "flex", justifyContent: "flex-end", gap: "var(--space-sm)", marginTop: "var(--space-lg)" }}>
      <button
        onClick={onCancel}
        style={{
          padding: "var(--space-sm) var(--space-lg)",
          borderRadius: "var(--border-radius)",
          background: "var(--bg-hover)",
          border: "none",
          cursor: "pointer",
          color: "var(--text-primary)",
        }}
      >
        Cancel
      </button>
      <button
        onClick={onSave}
        disabled={!dirty}
        style={{
          padding: "var(--space-sm) var(--space-lg)",
          borderRadius: "var(--border-radius)",
          background: dirty ? "var(--accent-bg)" : "var(--bg-hover)",
          border: "none",
          cursor: dirty ? "pointer" : "default",
          opacity: dirty ? 1 : 0.5,
          color: dirty ? "#fff" : "var(--text-muted)",
          fontWeight: 600,
        }}
      >
        Save
      </button>
    </div>
  );
}

export type SettingsTab = "general" | "automatic";

const TABS: readonly (readonly [SettingsTab, string])[] = [
  ["general", "General"],
  ["automatic", "Automatic behavior"],
];

function Tabs({ tab, onTab }: { tab: SettingsTab; onTab: (tab: SettingsTab) => void }) {
  return (
    <div role="tablist" style={{ display: "flex", borderBottom: "1px solid var(--border-color)", marginBottom: "var(--space-lg)" }}>
      {TABS.map(([id, label]) => (
        <button
          key={id}
          type="button"
          role="tab"
          aria-selected={tab === id}
          onClick={() => onTab(id)}
          style={{
            padding: "var(--space-sm) var(--space-lg)",
            cursor: "pointer",
            fontWeight: tab === id ? 600 : 400,
            color: tab === id ? "var(--accent)" : "var(--text-secondary)",
            borderBottom: `2px solid ${tab === id ? "var(--accent)" : "transparent"}`,
          }}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

export function PanelSettingsDialog({
  project,
  themeVariables,
  startOn = "general",
  onUpdate,
  onClose,
}: {
  project: ProjectConfig;
  /** The chosen theme's variables, null while it is being read or when it cannot be. */
  themeVariables: Record<string, unknown> | null;
  /** The tab it opens on. */
  startOn?: SettingsTab;
  /** The settings, with the project stylesheet when that changed too. */
  onUpdate: (s: UISettings, css?: string) => void;
  onClose: () => void;
}) {
  const { settings, pages, custom_css: sheet = "" } = project.ui;
  const [tab, setTab] = useState<SettingsTab>(startOn);
  const [draft, setDraft] = useState<UISettings>(settings);
  const [css, setCss] = useState(sheet);
  const [showDiscardConfirm, setShowDiscardConfirm] = useState(false);
  const restyled = css !== sheet;
  const dirty = restyled || JSON.stringify(draft) !== JSON.stringify(settings);

  const handleCancel = () => {
    if (dirty) { setShowDiscardConfirm(true); return; }
    onClose();
  };

  const handleSave = () => {
    if (restyled) onUpdate(draft, css);
    else if (dirty) onUpdate(draft);
    onClose();
  };

  const patch = (p: Partial<UISettings>) => setDraft((d) => ({ ...d, ...p }));

  return (
    <Modal
      onClose={handleCancel}
      label="Panel Settings"
      panelStyle={{
        padding: "var(--space-xl)",
        width: "min(1120px, 96vw)",
        height: "min(760px, 90vh)",
        display: "flex",
        flexDirection: "column",
      }}
    >
      <h3 style={{ fontSize: "var(--font-size-lg)", marginBottom: "var(--space-md)" }}>Panel Settings</h3>
      <Tabs tab={tab} onTab={setTab} />
      <div role="tabpanel" style={{ flex: 1, minHeight: 0, overflow: tab === "general" ? "auto" : "hidden" }}>
        {tab === "general" ? (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(320px, 1fr))", gap: "0 var(--space-xl)" }}>
            <div>
              <LookFields draft={draft} patch={patch} blank={blankLook(themeVariables, draft)} />
              <MotionFields draft={draft} patch={patch} />
            </div>
            <div>
              <LockAndIdleFields draft={draft} patch={patch} pages={pages} />
            </div>
          </div>
        ) : (
          <AutomaticBehaviorTab project={project} draft={draft} patch={patch} css={css} onCss={setCss} />
        )}
      </div>
      <DialogButtons dirty={dirty} onCancel={handleCancel} onSave={handleSave} />
      {showDiscardConfirm && (
        <ConfirmDialog
          title="Discard Changes"
          message="Discard unsaved settings changes?"
          confirmLabel="Discard"
          destructive
          onConfirm={onClose}
          onCancel={() => setShowDiscardConfirm(false)}
        />
      )}
    </Modal>
  );
}
