/**
 * A login box that saves on its own: a plugin's password or API key, the
 * Inter-System mesh key.
 *
 * The browser never receives a saved login. The server sends the "saved on
 * this system" marker in its place, and this field shows it as "Saved on this
 * system" with Change, never as a value. A login typed here lives only in this
 * field until its own Save sends it, so a form that saves itself as you type
 * never carries part of a password, and nothing a parent holds ever has one.
 *
 * Edit Device's saved logins look the same (views/devices/DeviceDialogs.tsx),
 * but go with that dialog's one Save.
 */
import { useId, useState, type ChangeEvent, type FocusEvent, type ReactNode } from "react";
import { KeyRound } from "lucide-react";
import { parseApiError } from "../../api/errors";
import { PASSWORD_MANAGER_IGNORE } from "./passwordManagers";
import { SecretTextArea } from "./SecretTextArea";
import type { SecretBox } from "./secretSetting";

/** Where a login stands on this system:
 *  - `saved`: the project marks it saved here and it is;
 *  - `needs_login`: the project marks it saved, but this system has none
 *    (a restore onto another system, an import without logins);
 *  - `none`: nothing is saved yet;
 *  - `checking`: not known yet. */
export type SavedLoginState = "saved" | "needs_login" | "none" | "checking";

export const NOT_SAVED_HERE = "Not saved on this system. Enter it here.";
export const KEEP_SAVED_PLACEHOLDER = "Leave blank to keep the saved one";

const smallButton: React.CSSProperties = {
  padding: "2px var(--space-sm)",
  borderRadius: "var(--border-radius)",
  background: "var(--bg-hover)",
  fontSize: "var(--font-size-sm)",
};

const inputStyle: React.CSSProperties = {
  flex: 1,
  // Below this the buttons wrap under the box rather than squeeze it (the
  // UI Builder's narrow Bindings panel).
  minWidth: 160,
  padding: "var(--space-sm) var(--space-md)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-surface)",
  color: "var(--text-primary)",
  fontSize: "var(--font-size-base)",
};

/** "Saved on this system" with Change, as Edit Device draws it. */
export function SavedOnThisSystem({
  label,
  onChange,
  actions,
}: {
  label: string;
  onChange: () => void;
  /** More buttons beside Change (the mesh key's Show). */
  actions?: ReactNode;
}) {
  const id = useId();
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", flexWrap: "wrap" }}>
      <KeyRound size={14} aria-hidden style={{ color: "var(--text-muted)", flexShrink: 0 }} />
      <span id={`${id}-saved`} style={{ fontSize: "var(--font-size-sm)", color: "var(--text-secondary)" }}>
        Saved on this system
      </span>
      {actions}
      <button
        type="button"
        aria-label={`Change ${label}`}
        aria-describedby={`${id}-saved`}
        onClick={onChange}
        style={smallButton}
      >
        Change
      </button>
    </div>
  );
}

/** The box a login is typed in: hidden like a password, except while it holds
 *  the value Generate made. `onLeave` runs when focus goes anywhere but the
 *  box's own buttons. */
function LoginBox({
  box,
  label,
  value,
  shown,
  describedBy,
  autoFocus,
  disabled,
  placeholder,
  onChange,
  onLeave,
}: {
  box: SecretBox;
  label: string;
  value: string;
  shown: boolean;
  describedBy?: string;
  autoFocus: boolean;
  disabled: boolean;
  placeholder?: string;
  onChange: (value: string) => void;
  onLeave: () => void;
}) {
  const shared = {
    "aria-label": label,
    "aria-describedby": describedBy,
    autoFocus,
    value,
    disabled,
    placeholder,
    onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => onChange(e.target.value),
    onBlur: (e: FocusEvent<HTMLInputElement | HTMLTextAreaElement>) => {
      if (!e.currentTarget.form?.contains(e.relatedTarget)) onLeave();
    },
    style: inputStyle,
  };
  if (box === "secret-text") return <SecretTextArea {...shared} />;
  return (
    <input
      type={shown ? "text" : "password"}
      autoComplete="new-password"
      {...PASSWORD_MANAGER_IGNORE}
      {...shared}
    />
  );
}

/** Generate, for a login the system can make itself (the mesh key); nothing
 *  without a `generate`. */
function GenerateButton({
  label,
  generate,
  disabled,
  onMade,
}: {
  label: string;
  generate?: () => string;
  disabled: boolean;
  onMade: (value: string) => void;
}) {
  if (!generate) return null;
  return (
    <button
      type="button"
      aria-label={`Generate ${label}`}
      disabled={disabled}
      onClick={() => onMade(generate())}
      style={smallButton}
    >
      Generate
    </button>
  );
}

/** Under the box: that the login is not saved here (`noteId`, which the box
 *  points at), and why the last Save failed. */
function FieldNotes({ noteId, error }: { noteId?: string; error: string | null }) {
  return (
    <>
      {noteId && (
        <div id={noteId} style={{ fontSize: 11, color: "var(--text-muted)", marginTop: "var(--space-xs)" }}>
          {NOT_SAVED_HERE}
        </div>
      )}
      {error && (
        <div role="alert" style={{ fontSize: 11, color: "var(--color-error)", marginTop: "var(--space-xs)" }}>
          {error}
        </div>
      )}
    </>
  );
}

export function SavedLoginField({
  label,
  state,
  onSave,
  box = "password",
  placeholder,
  savedActions,
  savedView,
  saveOnLeave,
  generate,
}: {
  label: string;
  state: SavedLoginState;
  /** Which box it is typed in (`secretBox`): one line unless its field is
   *  multi-line text. */
  box?: SecretBox;
  /** Send the login typed. Resolve `false` (or throw) when it was not saved,
   *  and the box stays open with what was typed; a thrown error's reason is
   *  shown under it. `generated` is true when the value is one Generate made
   *  and nobody has typed over. */
  onSave: (value: string, generated: boolean) => Promise<boolean | void>;
  /** For an empty box (nothing saved, or not saved here). */
  placeholder?: string;
  /** More buttons beside Change while the login is saved. */
  savedActions?: ReactNode;
  /** Drawn in place of "Saved on this system" while set (a shown mesh key). */
  savedView?: ReactNode;
  /** Save what was typed when the box is left for anywhere but its own
   *  buttons: on a surface whose other fields save themselves (a macro step,
   *  a control's action), its own Save is easy to miss. */
  saveOnLeave?: boolean;
  /** Offer Generate in the box: it fills in this function's value, shown
   *  until it is typed over, and saves nothing until Save. Only in the box,
   *  so a saved login is replaced through Change and never by one press. */
  generate?: () => string;
}) {
  const [changing, setChanging] = useState(false);
  const [value, setValue] = useState("");
  const [generated, setGenerated] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const noteId = useId();

  if (state === "checking") {
    return (
      <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}>
        Checking…
      </div>
    );
  }

  const close = () => {
    setChanging(false);
    setValue("");
    setGenerated(null);
    setError(null);
  };

  if (state === "saved" && !changing) {
    return savedView ? (
      <>{savedView}</>
    ) : (
      <SavedOnThisSystem label={label} onChange={() => setChanging(true)} actions={savedActions} />
    );
  }

  // A saved login being changed: blank keeps it. Otherwise there is nothing
  // to keep, and Save waits for something typed.
  const keeping = state === "saved";

  const save = async () => {
    if (value === "") {
      if (keeping) close();
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const saved = await onSave(value, value === generated);
      if (saved === false) return;
      close();
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div>
      <form
        style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-xs)", alignItems: "center" }}
        onSubmit={(e) => {
          e.preventDefault();
          void save();
        }}
      >
        <LoginBox
          box={box}
          label={label}
          value={value}
          shown={generated !== null && value === generated}
          describedBy={state === "needs_login" ? noteId : undefined}
          autoFocus={changing}
          disabled={saving}
          placeholder={keeping ? KEEP_SAVED_PLACEHOLDER : placeholder}
          onChange={setValue}
          onLeave={() => {
            if (saveOnLeave && value !== "") void save();
          }}
        />
        <GenerateButton
          label={label}
          generate={generate}
          disabled={saving}
          onMade={(made) => {
            setGenerated(made);
            setValue(made);
          }}
        />
        <button
          type="submit"
          aria-label={`Save ${label}`}
          disabled={saving || (!keeping && value === "")}
          style={{ ...smallButton, opacity: saving || (!keeping && value === "") ? 0.5 : 1 }}
        >
          {saving ? "Saving..." : "Save"}
        </button>
        {keeping && (
          <button type="button" onClick={close} disabled={saving} style={smallButton}>
            Cancel
          </button>
        )}
      </form>
      <FieldNotes noteId={state === "needs_login" ? noteId : undefined} error={error} />
    </div>
  );
}
