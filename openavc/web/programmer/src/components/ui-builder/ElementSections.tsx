/**
 * The Theme Studio's Elements section: one collapsible section per element
 * type (`elementControls.ts`), named as the palette names the type, each control writing a theme variable or the
 * type's element default, marked and resettable while it differs from the
 * saved theme. The section also decides which type's section is open: a
 * control clicked in the preview (the panel posts its type, same origin only)
 * opens that section alone, scrolls to it and outlines it for a moment, and the
 * arrow keys on a section's name move to the next or previous section and open
 * it alone. It is drawn only once a theme has loaded, so a click before then
 * opens nothing.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { ColorField } from "./ColorField";
import { CSS_VAR_FALLBACKS } from "./colorUtils";
import { ELEMENT_ORDER, ELEMENT_SECTIONS, hasElementSection, sectionName, type ElementControl } from "./elementControls";
import { numOrUndefined } from "./PropertySections/numericField";
import { ResetToSaved, StudioSection } from "./StudioParts";
import {
  differsFromSaved, elementDefaultsOf, variablesOf, withElementDefault, withVariable, type ThemeDraft,
} from "./themeEdits";
import { drawnValue, followedLabel, followedVariable } from "./themeReferences";
import { displayStyleValue, storeStyleValue } from "./uiBuilderHelpers";

type Refs = Record<string, HTMLDetailsElement | null>;
type ElementDefaults = Record<string, Record<string, unknown>>;

export function ElementSections({ draft }: { draft: ThemeDraft }) {
  const { theme, saved, edit } = draft;
  const current = { vars: variablesOf(theme), defaults: elementDefaultsOf(theme) };
  const asSaved = { vars: variablesOf(saved), defaults: elementDefaultsOf(saved) };
  const refs = useRef<Refs>({});
  const bodyRef = useRef<HTMLDivElement>(null);
  const focused = usePreviewClicks();
  useOpenWhenClicked(refs, focused.type, focused.clear);
  useArrowKeys(bodyRef, refs);

  const valueOf = (type: string, control: ElementControl, from: { vars: Record<string, unknown>; defaults: ElementDefaults }) =>
    control.source.kind === "var" ? from.vars[control.source.key] : from.defaults[type]?.[control.source.key];
  const setter = (type: string, control: ElementControl) => (next: unknown) => {
    const { kind, key } = control.source;
    if (kind === "var") edit((t) => withVariable(t, key, next));
    else edit((t) => withElementDefault(t, type, key, next));
  };

  return (
    <StudioSection title="Elements">
      <div ref={bodyRef} style={{ padding: 10 }}>
        {ELEMENT_SECTIONS.map((section) => (
          <details key={section.type} ref={(el) => { refs.current[section.type] = el; }} style={{ marginBottom: 6 }}>
            <summary
              style={{ cursor: "pointer", fontSize: 12, fontWeight: 600, color: "var(--text-primary)", padding: "4px 0" }}
            >
              {sectionName(section)}
            </summary>
            <div style={{ paddingLeft: 12, paddingTop: 4, display: "flex", flexDirection: "column", gap: 4 }}>
              {section.controls.map((control) => (
                <ControlRow
                  key={`${control.source.kind}:${control.source.key}`}
                  control={control}
                  value={valueOf(section.type, control, current)}
                  saved={valueOf(section.type, control, asSaved)}
                  variables={current.vars}
                  onChange={setter(section.type, control)}
                />
              ))}
            </div>
          </details>
        ))}
      </div>
    </StudioSection>
  );
}

/** The element type a control clicked in the preview asks for, until it has been opened. */
function usePreviewClicks() {
  const [type, setType] = useState<string | null>(null);
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      // The preview is served from this origin; another window must not pick the section.
      if (e.origin !== window.location.origin) return;
      if (e.data?.type !== "openavc:theme-element-click") return;
      const elType = e.data.elementType as string;
      if (hasElementSection(elType)) setType(elType);
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, []);
  const clear = useCallback(() => setType(null), []);
  return { type, clear };
}

const OUTLINE_MS = 1200;

function setOutline(el: HTMLElement, on: boolean) {
  el.style.outline = on ? "2px solid var(--accent)" : "";
  el.style.outlineOffset = on ? "-2px" : "";
  el.style.borderRadius = on ? "4px" : "";
}

/** Open the asked-for section alone, scroll to it and outline it for a moment, then forget the ask. */
function useOpenWhenClicked(refs: { current: Refs }, type: string | null, clear: () => void) {
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => {
    if (!type) return;
    if (timer.current) clearTimeout(timer.current);
    for (const ref of Object.values(refs.current)) if (ref) setOutline(ref, false);
    for (const [t, ref] of Object.entries(refs.current)) if (ref) ref.open = t === type;
    const target = refs.current[type];
    if (target) {
      target.scrollIntoView({ behavior: "smooth", block: "nearest" });
      setOutline(target, true);
      timer.current = setTimeout(() => {
        setOutline(target, false);
        timer.current = undefined;
      }, OUTLINE_MS);
    }
    clear();
  }, [refs, type, clear]);
  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);
}

/** ArrowUp and ArrowDown on a section's name: the previous or next section, opened alone, its name focused. */
function useArrowKeys(bodyRef: { current: HTMLDivElement | null }, refs: { current: Refs }) {
  useEffect(() => {
    const body = bodyRef.current;
    if (!body) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
      const current = focusedSectionIndex(body, refs.current);
      if (current < 0) return;
      e.preventDefault();
      const next = refs.current[ELEMENT_ORDER[stepped(current, e.key === "ArrowDown")]];
      if (next) openFromKeys(refs.current, next);
    };
    body.addEventListener("keydown", onKey);
    return () => body.removeEventListener("keydown", onKey);
  }, [bodyRef, refs]);
}

/** The next place in the order, or the previous, stopping at either end. */
function stepped(current: number, down: boolean): number {
  return down ? Math.min(current + 1, ELEMENT_ORDER.length - 1) : Math.max(current - 1, 0);
}

function openFromKeys(refs: Refs, next: HTMLDetailsElement) {
  for (const ref of Object.values(refs)) if (ref) ref.open = false;
  next.open = true;
  next.querySelector("summary")?.focus();
  next.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

/** Which section's name has the focus, as its place in the order; -1 when none. */
function focusedSectionIndex(body: HTMLElement, refs: Refs): number {
  const active = document.activeElement;
  if (!active || !body.contains(active)) return -1;
  const details = active.closest("summary")?.parentElement;
  if (!details) return -1;
  return ELEMENT_ORDER.indexOf(Object.entries(refs).find(([, ref]) => ref === details)?.[0] || "");
}

interface ControlRowProps {
  control: ElementControl;
  value: unknown;
  saved: unknown;
  /** The theme's variables, which a value that follows one is drawn from. */
  variables: Record<string, unknown>;
  onChange: (next: unknown) => void;
}

const isBoxShadow = (control: ElementControl) =>
  control.source.kind === "default" && control.source.key === "box_shadow";

function ControlRow({ control, value, saved, variables, onChange }: ControlRowProps) {
  const modified = differsFromSaved(value, saved);
  const tall = isBoxShadow(control);
  return (
    <div>
      <div style={{ display: "flex", gap: 6, alignItems: tall ? "flex-start" : "center" }}>
        <label
          title={control.hint}
          style={{
            width: 130,
            fontSize: 10,
            color: modified ? "var(--accent)" : "var(--text-muted)",
            fontWeight: modified ? 600 : 400,
            paddingTop: tall ? 4 : 0,
          }}
        >
          {control.label}
        </label>
        {controlField(control, value, variables, onChange)}
        {modified && <ResetToSaved saved={saved} size={10} onReset={() => onChange(saved)} />}
      </div>
      {control.hint && (
        <div style={{ fontSize: 9, color: "var(--text-muted)", paddingLeft: 136, marginTop: 1, lineHeight: 1.3 }}>
          {control.hint}
        </div>
      )}
    </div>
  );
}

/** The field a control is edited in, by its type. */
function controlField(
  control: ElementControl, value: unknown, variables: Record<string, unknown>, onChange: (next: unknown) => void,
) {
  if (control.type === "color") return colorField(control, value, variables, onChange);
  if (control.type === "number") return lengthField(control.source.key, value, onChange);
  const text = String(value ?? "");
  if (isBoxShadow(control)) {
    return (
      <textarea
        value={text}
        onChange={(e) => onChange(e.target.value)}
        placeholder="none"
        title={text}
        rows={2}
        spellCheck={false}
        style={{ flex: 1, fontSize: 10, fontFamily: "monospace", resize: "vertical", minHeight: 32, lineHeight: 1.3 }}
      />
    );
  }
  return (
    <input
      type="text"
      value={text}
      onChange={(e) => onChange(e.target.value)}
      placeholder="none"
      title={text}
      style={{ flex: 1, fontSize: 10, fontFamily: "monospace" }}
    />
  );
}

/**
 * A colour. A cleared colour that lives in a variable inherits the panel's own
 * default for it; one that lives in the element defaults inherits from the
 * theme, with no one value to name. An element default that follows one of the
 * theme's colours shows that colour as the panel draws it, marked.
 */
function colorField(
  control: ElementControl, value: unknown, variables: Record<string, unknown>, onChange: (next: unknown) => void,
) {
  const inherits = control.source.kind === "var" ? CSS_VAR_FALLBACKS[control.source.key] : undefined;
  return (
    <ColorField value={value} inherits={inherits} follows={followed(value, variables)} fontSize={10} onChange={onChange} />
  );
}

/** The theme colour a value follows and the colour it draws; none for a value that follows none it can draw. */
function followed(value: unknown, variables: Record<string, unknown>): { label: string; colour: string } | undefined {
  const variable = followedVariable(value);
  const colour = drawnValue(value, variables);
  return variable && colour != null ? { label: followedLabel(variable), colour: String(colour) } : undefined;
}

/** A length typed in pixels and stored in rem; emptied, it is cleared. */
function lengthField(key: string, value: unknown, onChange: (next: unknown) => void) {
  return (
    <input
      type="number"
      value={value == null || value === "" ? "" : (displayStyleValue(key, Number(value)) as number)}
      onChange={(e) => onChange(storeStyleValue(key, numOrUndefined(e.target.value)))}
      style={{ flex: 1, fontSize: 10 }}
    />
  );
}
