import { useNavigationStore } from "../../store/navigationStore";

const buttonStyle: React.CSSProperties = {
  padding: "2px 10px",
  borderRadius: 4,
  border: "1px solid var(--border-color)",
  background: "transparent",
  color: "var(--text-primary)",
  fontSize: 12,
  cursor: "pointer",
};

const settingsButtonStyle: React.CSSProperties = {
  ...buttonStyle, border: "none", background: "var(--accent-bg)", color: "var(--text-on-accent)",
};

/** What became of a setting that goes back by itself unless the Programmer is
 *  opened: "Kept: ...", or "... went back ..." with the way to Settings. */
export function WentBackBanner({ message, wentBack, testId, onDismiss }: {
  message: string;
  wentBack: boolean;
  testId: string;
  onDismiss: () => void;
}) {
  return (
    <div
      role="status"
      data-testid={testId}
      style={{
        display: "flex", alignItems: "center", justifyContent: "space-between",
        gap: "var(--space-md)",
        padding: "var(--space-sm) var(--space-md)",
        background: "var(--bg-surface)",
        borderBottom: "1px solid var(--border-color)",
        borderLeft: `3px solid ${wentBack ? "rgb(255, 152, 0)" : "var(--accent)"}`,
        fontSize: 13, color: "var(--text-primary)", flexShrink: 0,
      }}
    >
      <span>{message}</span>
      <div style={{ display: "flex", gap: "var(--space-sm)", flexShrink: 0 }}>
        {wentBack && (
          <button
            type="button"
            onClick={() => useNavigationStore.getState().navigateTo("settings")}
            style={settingsButtonStyle}
          >
            Settings
          </button>
        )}
        <button type="button" onClick={onDismiss} style={buttonStyle}>
          Dismiss
        </button>
      </div>
    </div>
  );
}
