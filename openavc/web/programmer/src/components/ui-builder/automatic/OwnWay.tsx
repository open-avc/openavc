/**
 * What a project does in place of something the panel no longer does on its
 * own: the names its stylesheet can use, the state keys a control, macro or
 * script can read, the event, and an example that works as it stands. Shown
 * under a behavior that is off, in Panel Settings > Automatic behavior.
 */
import { useState, type CSSProperties, type ReactNode } from "react";
import { ExternalLink } from "lucide-react";
import { parseApiError } from "../../../api/errors";
import { useProjectStore } from "../../../store/projectStore";
import { CopyButton } from "../../shared/CopyButton";
import { InlineError } from "../../shared/InlineError";
import { addStarterScript } from "./starterScript";
import { DOCS_PAGE, starterState, withoutStarter, withStarter, type Behavior, type Named } from "./behaviors";

const BOX: CSSProperties = {
  marginTop: "var(--space-sm)",
  padding: "var(--space-md)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  background: "var(--bg-base)",
  display: "flex",
  flexDirection: "column",
  gap: "var(--space-md)",
};
const TITLE: CSSProperties = { fontSize: "var(--font-size-sm)", fontWeight: 600 };
const NOTE: CSSProperties = { fontSize: 11, color: "var(--text-muted)" };
const MONO: CSSProperties = { fontFamily: "var(--font-mono, monospace)", fontSize: 11 };
const CODE: CSSProperties = {
  ...MONO,
  margin: 0,
  padding: "var(--space-sm)",
  maxHeight: 180,
  overflow: "auto",
  whiteSpace: "pre",
  background: "var(--bg-surface)",
  borderRadius: "var(--border-radius)",
};
const BUTTON: CSSProperties = {
  padding: "3px 10px",
  fontSize: 12,
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-hover)",
  color: "var(--text-primary)",
  cursor: "pointer",
};

/** Names and what each says, each with a copy button. */
function Names({ names }: { names: readonly Named[] }) {
  return (
    <ul style={{ listStyle: "none", margin: 0, padding: 0, display: "flex", flexDirection: "column", gap: 2 }}>
      {names.map(({ name, means }) => (
        <li key={name} style={{ display: "flex", gap: 6, alignItems: "baseline" }}>
          <code style={{ ...MONO, color: "var(--accent)", whiteSpace: "nowrap" }}>{name}</code>
          <CopyButton value={name} title={`Copy ${name}`} />
          <span style={NOTE}>{means}</span>
        </li>
      ))}
    </ul>
  );
}

function Part({ title, note, children }: { title: string; note?: string; children?: ReactNode }) {
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
      <div style={TITLE}>{title}</div>
      {note && <div style={NOTE}>{note}</div>}
      {children}
    </div>
  );
}

function Example({ text, action }: { text: string; action: ReactNode }) {
  return (
    <>
      <pre style={CODE}>{text.trim()}</pre>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
        {action}
        <CopyButton value={text} title="Copy the example" size={14} />
      </div>
    </>
  );
}

/** The stylesheet example: put in the draft stylesheet, and taken out again. */
export function StarterStyle({ starter, css, onCss }: { starter: string; css: string; onCss: (css: string) => void }) {
  const state = starterState(css, starter);
  if (state === "added") {
    return (
      <>
        <button type="button" style={BUTTON} onClick={() => onCss(withoutStarter(css, starter))}>
          Remove from stylesheet
        </button>
        <span style={NOTE}>In your stylesheet. Change it there after you save.</span>
      </>
    );
  }
  if (state === "edited") return <span style={NOTE}>Your stylesheet has its own version of this.</span>;
  return (
    <button type="button" style={BUTTON} onClick={() => onCss(withStarter(css, starter))}>
      Add to stylesheet
    </button>
  );
}

/** The example script: created at once, since a script is a file of its own. */
function StarterScript({ script }: { script: NonNullable<Behavior["script"]> }) {
  const there = useProjectStore((s) => Boolean(s.project?.scripts?.some((each) => each.id === script.id)));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const create = async () => {
    setBusy(true);
    setError("");
    try {
      await addStarterScript(script);
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setBusy(false);
    }
  };
  if (there) {
    return (
      <span style={NOTE}>
        The script {script.id} is in this project and running. Bind a label&apos;s text to var.{script.variable.id} to show it.
      </span>
    );
  }
  return (
    <>
      <button type="button" style={BUTTON} disabled={busy} onClick={() => void create()}>
        {busy ? "Creating..." : "Create script"}
      </button>
      {error && <InlineError message={error} />}
    </>
  );
}

export function OwnWay({ behavior, css, onCss }: {
  behavior: Behavior;
  /** The project stylesheet as the dialog holds it, and a change to it. */
  css: string;
  onCss: (css: string) => void;
}) {
  const { styles, keys, event, script } = behavior;
  return (
    <div style={BOX} role="group" aria-label={`${behavior.label}: do it your own way`}>
      <div>
        <div style={TITLE}>Do it your own way</div>
        <div style={NOTE}>{behavior.off}</div>
      </div>
      {styles && (
        <Part title="Style it" note="The panel puts these on a control when it happens. Use them in the project stylesheet.">
          <Names names={styles} />
          {behavior.tip && <div style={NOTE}>{behavior.tip}</div>}
          {behavior.css && (
            <Example text={behavior.css} action={<StarterStyle starter={behavior.css} css={css} onCss={onCss} />} />
          )}
        </Part>
      )}
      {keys && (
        <Part title="Show it in a control" note="Bind a control to one of these, or use it in Visible when.">
          <Names names={keys} />
        </Part>
      )}
      {event && (
        <Part title="Answer it with a macro or script" note="Use this event in an Event trigger or a script.">
          <Names names={[event]} />
          {behavior.tip && <div style={NOTE}>{behavior.tip}</div>}
          {script && <Example text={script.source} action={<StarterScript script={script} />} />}
        </Part>
      )}
      <a
        href={`${DOCS_PAGE}#${behavior.anchor}`}
        target="_blank"
        rel="noopener noreferrer"
        style={{ fontSize: 12, color: "var(--accent)", display: "inline-flex", alignItems: "center", gap: 4 }}
      >
        More examples <ExternalLink size={12} />
      </a>
    </div>
  );
}
