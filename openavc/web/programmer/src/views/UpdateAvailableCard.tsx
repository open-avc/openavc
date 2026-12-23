import { ArrowRight, ArrowUpCircle } from "lucide-react";
import { useNavigationStore } from "../store/navigationStore";
import { availableUpdates } from "./updatesHelpers";
import { cardStyle } from "./updatesStyles";

/** On the Dashboard: a newer OpenAVC, or newer panel software on appliance
 *  hardware, and the way to the System Updates page. Draws nothing when
 *  neither is available. */
export function UpdateAvailableCard({ liveState }: { liveState: Record<string, unknown> }) {
  const { openavc, text } = availableUpdates(
    liveState["system.update_available"], liveState["system.panel_software.available_version"],
  );
  if (!text) return null;
  return (
    <div
      onClick={() => useNavigationStore.getState().navigateTo("updates")}
      style={{
        ...cardStyle,
        marginBottom: "var(--space-xl)",
        borderColor: "rgba(138,180,147,0.3)",
        display: "flex",
        alignItems: "center",
        gap: "var(--space-md)",
        cursor: "pointer",
      }}
      onMouseEnter={(e) => (e.currentTarget.style.background = "var(--bg-hover)")}
      onMouseLeave={(e) => (e.currentTarget.style.background = "var(--bg-surface)")}
    >
      <ArrowUpCircle size={20} style={{ color: "var(--accent)", flexShrink: 0 }} />
      <div style={{ flex: 1 }}>
        <div style={{ fontWeight: 500, fontSize: "var(--font-size-sm)" }}>{text}</div>
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginTop: 2 }}>
          {openavc ? "View changelog and install" : "View and install"}
        </div>
      </div>
      <ArrowRight size={14} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
    </div>
  );
}
