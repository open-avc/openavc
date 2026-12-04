/**
 * A Web Page element's fields: the page it shows, which part of that page,
 * and what the page is allowed.
 *
 * The address is written to the element when the field is left, not as it is
 * typed: the canvas draws the real page, and a half-typed address is another
 * address. What the panel will not show is said under the field by the
 * panel's own rule (webAddress.ts).
 *
 * The ranges and the permission words are the project schema's
 * (`PROJECT_VALUES.UIElement`), so a number the schema would refuse is never
 * written and a word it does not offer is never ticked.
 */
import { PROJECT_VALUES } from "../../../api/projectValues.gen";
import { NumericInput } from "../../shared/NumericInput";
import { ADDRESS_REFUSAL_WORDS, addressRefusal } from "../webAddress";
import { furthestLeft } from "../webView";
import { CheckboxRow, FieldHint, FieldRow, SubSection, type FieldProps } from "./FieldRow";
import { useDraftText } from "./useDraftText";

const VALUES = PROJECT_VALUES.UIElement;
const PERMISSIONS = VALUES.sandbox_permissions.words;

/** What each permission is called, and what ticking it lets the page do. */
const PERMISSION_WORDS: Record<(typeof PERMISSIONS)[number], { label: string; does: string }> = {
  "allow-forms": { label: "Forms", does: "Send a form, such as a sign-in or a settings page" },
  "allow-modals": { label: "Dialogs", does: "Open message boxes" },
  "allow-popups": { label: "Pop-ups", does: "Open a link in a new window" },
  "allow-same-origin": { label: "Sign-in", does: "Keep its sign-in and saved settings. Many device pages need this" },
};

export function WebPageFields({ element, onChange }: FieldProps) {
  return (
    <>
      <UrlField element={element} onChange={onChange} />
      <ViewFields element={element} onChange={onChange} />
      <PermissionFields element={element} onChange={onChange} />
    </>
  );
}

/** The page's address, written when the field is left. */
function UrlField({ element, onChange }: FieldProps) {
  const url = element.url ?? "";
  const { draft, setDraft, inputProps } = useDraftText(url, element.id, (typed) => {
    const trimmed = typed.trim();
    setDraft(trimmed);
    if (trimmed !== url) onChange({ url: trimmed });
  });
  const refusal = addressRefusal(draft, window.location.href);
  return (
    <>
      <FieldRow label="URL">
        <input {...inputProps} placeholder="http://192.168.1.50/" spellCheck={false} style={{ flex: 1, fontSize: 11 }} />
      </FieldRow>
      {refusal && refusal !== "none" ? (
        <FieldHint tone="warning">{ADDRESS_REFUSAL_WORDS[refusal]}</FieldHint>
      ) : (
        <FieldHint>Some sites do not allow being shown inside another page. Those stay blank or show an error.</FieldHint>
      )}
    </>
  );
}

/** One of the numbers that choose which part of the page shows. */
function ViewNumber({
  element,
  onChange,
  field,
  label,
  unit,
  placeholder,
  step,
}: FieldProps & {
  field: "web_page_width" | "web_page_height" | "web_zoom" | "web_left" | "web_top";
  label: string;
  unit: string;
  placeholder: string;
  step: number;
}) {
  const range = VALUES[field];
  return (
    <FieldRow label={label}>
      {/* Held to the schema's range as it is written: a number past it would fail the whole save. */}
      <NumericInput
        owner={`${element.id}/${field}`}
        value={element[field] ?? undefined}
        onCommit={(value) => onChange({ [field]: value })}
        allowEmpty
        integer={range.integer}
        min={range.min}
        max={range.max}
        step={step}
        placeholder={placeholder}
        style={{ flex: 1 }}
      />
      <span style={{ fontSize: 10, color: "var(--text-muted)" }}>{unit}</span>
    </FieldRow>
  );
}

/**
 * What From Left does at the element's Page Width and Zoom, said under the
 * field: nothing at a Zoom of 100, and no further than where the page's
 * right edge meets the box's (webView.ts). With no Page Width the page is
 * as wide as the box, so the limit is another number on every screen.
 */
function LeftLimit({ element }: { element: FieldProps["element"] }) {
  const left = element.web_left ?? 0;
  const zoom = element.web_zoom ?? 100;
  if (zoom <= 100) {
    if (left <= 0) return null;
    return (
      <FieldHint tone="warning">
        From Left does nothing at a Zoom of 100, where the whole width of the page is in the box.
      </FieldHint>
    );
  }
  if (element.web_page_width == null) {
    return (
      <FieldHint>
        With no Page Width, how far From Left goes depends on the size of the box on each screen. Set a Page Width
        to make it the same on every screen.
      </FieldHint>
    );
  }
  const limit = Math.floor(furthestLeft(element.web_page_width, zoom));
  if (left > limit) {
    return (
      <FieldHint tone="warning">
        From Left stops at {limit} at this Page Width and Zoom, where the page's right edge meets the box's.
      </FieldHint>
    );
  }
  return <FieldHint>From Left goes up to {limit} at this Page Width and Zoom.</FieldHint>;
}

/** Which part of the page shows, and whether it can be scrolled. */
function ViewFields({ element, onChange }: FieldProps) {
  return (
    <>
      <SubSection label="Part of the page shown" />
      <ViewNumber
        element={element} onChange={onChange} field="web_page_width"
        label="Page Width" unit="px" placeholder="Box width" step={10}
      />
      <FieldHint>How wide the page is drawn before it is fitted to the box. A wider page shows more of it, smaller.</FieldHint>
      <ViewNumber
        element={element} onChange={onChange} field="web_page_height"
        label="Page Height" unit="px" placeholder="To the box" step={10}
      />
      <FieldHint>
        How tall the page's window is. Left empty, the window ends at the bottom of the box, and a page with a
        footer or a bottom bar draws it there.
      </FieldHint>
      <ViewNumber
        element={element} onChange={onChange} field="web_zoom"
        label="Zoom" unit="%" placeholder="100" step={10}
      />
      <ViewNumber
        element={element} onChange={onChange} field="web_left"
        label="From Left" unit="px" placeholder="0" step={10}
      />
      <LeftLimit element={element} />
      <ViewNumber
        element={element} onChange={onChange} field="web_top"
        label="From Top" unit="px" placeholder="0" step={10}
      />
      <FieldHint>
        Where on the page the box starts, in the page's own pixels. From Left needs a Zoom over 100. The box shows
        that fixed part of the page: if the page rearranges itself, something else shows there.
      </FieldHint>
      <CheckboxRow
        label="Scrolling"
        checked={element.web_scroll_lock === true}
        onToggle={(locked) => onChange({ web_scroll_lock: locked ? true : undefined })}
      >
        Lock the page where it is
      </CheckboxRow>
    </>
  );
}

/** What the page may do beyond running scripts. */
function PermissionFields({ element, onChange }: FieldProps) {
  const held = element.sandbox_permissions ?? [];
  const toggle = (word: string, on: boolean) => {
    // A word this version does not offer stays as written; the ticked ones
    // are kept in the order the schema lists them.
    const others = held.filter((w) => !(PERMISSIONS as readonly string[]).includes(w));
    const ticked = PERMISSIONS.filter((w) => (w === word ? on : held.includes(w)));
    const next = [...ticked, ...others];
    onChange({ sandbox_permissions: next.length > 0 ? next : undefined });
  };
  return (
    <>
      <SubSection label="The page may" />
      {PERMISSIONS.map((word) => (
        <CheckboxRow
          key={word}
          label={PERMISSION_WORDS[word].label}
          checked={held.includes(word)}
          onToggle={(on) => toggle(word, on)}
        >
          {PERMISSION_WORDS[word].does}
        </CheckboxRow>
      ))}
      <FieldHint>Scripts in the page always run. The page cannot see or control anything in OpenAVC.</FieldHint>
      {held.includes("allow-same-origin") && (
        <FieldHint>
          Some device pages cannot stay signed in inside a box, whatever is ticked. Try the page on the panel it is
          for.
        </FieldHint>
      )}
    </>
  );
}
