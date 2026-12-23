/**
 * What the panel does on its own for one control, where the control is to
 * differ from the project: Style > Automatic behavior, and beside a button's
 * actions the one of these its macro is about. Each list starts at "Same as
 * panel", naming what that is now. The project's own choices are Panel
 * Settings > Automatic behavior, which both open.
 */
import { useContext, useState, type CSSProperties } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { ElementAutomatic, MacroRunningLook, UIElement } from "../../../api/types";
import {
  BEHAVIORS, choiceLabel, controlBehavior, isOff, MACRO_LOOKS, projectChoice, type Behavior,
} from "../automatic/behaviors";
import { actionsInPlace } from "../bindingActions";
import { AutomaticPanelContext } from "./automaticPanel";

const NOTE: CSSProperties = { fontSize: 10, color: "var(--text-muted)", marginTop: 2 };
const LINK: CSSProperties = { fontSize: 11, color: "var(--accent)", cursor: "pointer", padding: 0, textAlign: "left" };

interface AutomaticProps {
  element: UIElement;
  onChange: (patch: Partial<UIElement>) => void;
}

type Pick = boolean | MacroRunningLook;

const ON_OFF: readonly (readonly [string, string, Pick])[] = [["on", "On", true], ["off", "Off", false]];
const LOOKS: readonly (readonly [string, string, Pick])[] = MACRO_LOOKS.map(([look, label]) => [look, label, look]);

const picksOf = (behavior: Behavior) => (behavior.control === "macro_running" ? LOOKS : ON_OFF);

/** The control's choices with this one made; one it leaves to the project is not kept. */
function withChoice(automatic: ElementAutomatic | null | undefined, key: keyof ElementAutomatic, pick: Pick | undefined) {
  const next: Record<string, unknown> = { ...automatic, [key]: pick };
  for (const [name, value] of Object.entries(next)) if (value == null) delete next[name];
  return { automatic: Object.keys(next).length ? (next as ElementAutomatic) : undefined };
}

const namesOf = (named: Behavior["styles"]) => named?.map(({ name }) => name).join(", ");

/** What an off behavior leaves the control doing, and what to use in its place. */
function WhenOff({ behavior }: { behavior: Behavior }) {
  return (
    <div style={{ ...NOTE, display: "flex", flexDirection: "column", gap: 4 }}>
      <div>{behavior.off}</div>
      {behavior.styles && <div>Style it with {namesOf(behavior.styles)} in the project stylesheet.</div>}
      {behavior.keys && <div>To show it in another control, use {namesOf(behavior.keys)}.</div>}
      {behavior.event && <div>To answer it with a macro or script, use the event {behavior.event.name}.</div>}
    </div>
  );
}

/** One behavior's list for this control. */
function ChoiceRow({ behavior, label, element, onChange }: AutomaticProps & { behavior: Behavior; label: string }) {
  const key = behavior.control as keyof ElementAutomatic;
  const own = element.automatic?.[key];
  const picks = picksOf(behavior);
  const project = projectChoice(useContext(AutomaticPanelContext).settings, behavior);
  const chosen = own ?? project;
  return (
    <div>
      <label style={{ fontSize: 11, color: own == null ? "var(--text-muted)" : "var(--text-primary)", display: "block" }}>
        {label}
        <select
          value={picks.find(([, , pick]) => pick === own)?.[0] ?? ""}
          onChange={(e) => onChange(withChoice(element.automatic, key, picks.find(([id]) => id === e.target.value)?.[2]))}
          style={{ width: "100%", marginTop: 2 }}
        >
          <option value="">Same as panel ({choiceLabel(project)})</option>
          {picks.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
        </select>
      </label>
      {isOff(chosen) && <WhenOff behavior={behavior} />}
    </div>
  );
}

/** Opens Panel Settings > Automatic behavior. */
function OpenAll({ children }: { children: string }) {
  const { open } = useContext(AutomaticPanelContext);
  return open ? <button type="button" onClick={open} style={LINK}>{children}</button> : null;
}

/** Style > Automatic behavior: every one of these that can happen to this control. */
export function AutomaticProperties(props: AutomaticProps) {
  const { element } = props;
  const [open, setOpen] = useState(false);
  const fitting = BEHAVIORS.filter((behavior) => behavior.control && behavior.fits(element.type));
  if (!fitting.length) return null;
  const own = Object.keys(element.automatic ?? {}).length > 0;
  const Arrow = open ? ChevronDown : ChevronRight;
  return (
    <div style={{ marginTop: "var(--space-sm)" }}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
        style={{ display: "flex", alignItems: "center", gap: 4, width: "100%", cursor: "pointer", padding: "4px 0", fontSize: 11 }}
      >
        <Arrow size={12} />
        <span style={{ fontWeight: 600 }}>Automatic behavior</span>
        <span style={{ color: own ? "var(--accent)" : "var(--text-muted)" }}>{own ? "Changed here" : "Same as panel"}</span>
      </button>
      {open && (
        <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-sm)", paddingLeft: 16 }}>
          {fitting.map((behavior) => <ChoiceRow key={behavior.setting} {...props} behavior={behavior} label={behavior.label} />)}
          <OpenAll>See each one and change the whole panel</OpenAll>
        </div>
      )}
    </div>
  );
}

/** Whether the control shows a macro running: one its press can run, on a type that marks it. */
function showsMacroRunning(element: UIElement): boolean {
  return controlBehavior("macro_running").fits(element.type)
    && actionsInPlace(element).some(([, , action]) => action.action === "macro");
}

/** Beside a control's actions: how it shows that the macro it starts is running. */
export function MacroLookRow(props: AutomaticProps) {
  if (!showsMacroRunning(props.element)) return null;
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4, padding: "var(--space-sm) 0" }}>
      <ChoiceRow {...props} behavior={controlBehavior("macro_running")} label="While its macro runs" />
      <OpenAll>See how each one looks</OpenAll>
    </div>
  );
}
