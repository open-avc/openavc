import { Loader2 } from "lucide-react";
import type { AuditAutoPass } from "../../../../api/auditClient";
import { autoPassShown } from "../auditHelpers";
import { ErrorLine } from "../auditParts";
import { buttonStyle, hintStyle, labelStyle, panelStyle, spinStyle } from "../auditStyles";

interface Props {
  auto: AuditAutoPass | null | undefined;
  /** Another command, the status queries or a setting is being sent or watched. */
  held: boolean;
  /** The start or stop request is on its way. */
  waiting: boolean;
  error: string;
  onStart: () => void;
  onStop: () => void;
}

/** The automatic commands on the Commands step: what they do, the button,
 *  how far they have got, and why each other command is not tried. */
export function AutoPassPanel({ auto, held, waiting, error, onStart, onStop }: Props) {
  if (!auto || !autoPassShown(auto)) return null;
  const running = auto.status === "running";
  return (
    <div style={{ ...panelStyle, marginBottom: "var(--space-md)" }}>
      <div style={labelStyle}>Automatic commands</div>
      <div style={{ fontSize: "var(--font-size-sm)" }}>
        Each command that can be checked and put back is sent to the device, one at a time. It
        changes what the device is doing, what the device then reports is checked, and the earlier
        value is sent back before the next one.
      </div>
      <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", marginTop: "var(--space-sm)" }}>
        <AutoPassButton auto={auto} held={held} waiting={waiting} onStart={onStart} onStop={onStop} />
        <span role="status" style={{ fontSize: "var(--font-size-sm)", color: "var(--text-secondary)" }}>
          {running ? `Trying command ${Math.max(auto.steps.length, 1)}.` : auto.summary}
        </span>
      </div>
      {auto.status === "idle" && auto.can_try === 0 && (
        <div style={hintStyle}>No command can be tried automatically now.</div>
      )}
      <NotTried items={auto.not_tried} />
      {error && (
        <div style={{ marginTop: "var(--space-sm)" }}>
          <ErrorLine text={error} />
        </div>
      )}
    </div>
  );
}

/** Stop while they run; otherwise the button that starts them, naming how many. */
function AutoPassButton({ auto, held, waiting, onStart, onStop }: Omit<Props, "error" | "auto"> & { auto: AuditAutoPass }) {
  const spinner = waiting && <Loader2 size={14} style={spinStyle} />;
  if (auto.status === "running") {
    return (
      <button type="button" onClick={onStop} disabled={waiting} style={buttonStyle("muted", waiting)}>
        {spinner}
        Stop
      </button>
    );
  }
  const count = Math.min(auto.can_try, auto.max_tries);
  const disabled = waiting || held || count === 0;
  return (
    <button type="button" onClick={onStart} disabled={disabled} style={buttonStyle("muted", disabled)}>
      {spinner}
      Try {count} command{count === 1 ? "" : "s"} automatically
    </button>
  );
}

/** Each command not tried automatically, and why, folded away. */
function NotTried({ items }: { items: AuditAutoPass["not_tried"] }) {
  if (items.length === 0) return null;
  return (
    <details style={{ marginTop: "var(--space-sm)", fontSize: "var(--font-size-sm)" }}>
      <summary>Not tried automatically ({items.length})</summary>
      <ul style={{ margin: "var(--space-xs) 0 0", paddingLeft: "var(--space-lg)" }}>
        {items.map((n) => (
          <li key={n.command}>
            {n.label}: {n.why}
          </li>
        ))}
      </ul>
    </details>
  );
}
