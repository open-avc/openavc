/**
 * THE line across the top of the app, above every view, that says something
 * is wrong with the project: a failed save (SaveFailedBanner), a failed load
 * (ProjectLoadFailedBanner) and a version conflict (ConflictBanner), drawn
 * alike so they read as one kind of message. The reason on the left, the
 * answers on the right, the stronger one first.
 */
import type { CSSProperties, ReactNode } from "react";

/** A line saying something failed, announced to a screen reader as it
 *  appears; `waiting` for a save that has not failed yet and will be tried
 *  again, which counts down each second and is not announced. */
export function ProjectBanner({
  waiting = false,
  children,
  actions,
}: {
  waiting?: boolean;
  /** What happened, in words. */
  children: ReactNode;
  /** Its buttons. */
  actions?: ReactNode;
}) {
  return (
    <div role={waiting ? undefined : "alert"} style={waiting ? waitBannerStyle : bannerStyle}>
      <span style={BANNER_TEXT_STYLE}>{children}</span>
      {actions}
    </div>
  );
}

const bannerStyle: CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: 12,
  padding: "6px 16px",
  background: "rgba(244,67,54,0.15)",
  color: "var(--color-error)",
  fontSize: "var(--font-size-sm)",
  borderBottom: "1px solid var(--color-error)",
  flexShrink: 0,
};

/** A save waiting to be tried again: the same line, in the warning colour,
 *  since nothing has failed yet. */
const waitBannerStyle: CSSProperties = {
  ...bannerStyle,
  background: "rgba(255,152,0,0.12)",
  color: "var(--color-warning)",
  borderBottom: "1px solid var(--color-warning)",
};

const BANNER_TEXT_STYLE: CSSProperties = { flex: 1 };

const button: CSSProperties = {
  padding: "2px 10px",
  fontSize: 11,
  borderRadius: 3,
  background: "transparent",
  cursor: "pointer",
};

export const bannerButtonStyle: Record<"strong" | "quiet", CSSProperties> = {
  strong: { ...button, fontWeight: 600, border: "1px solid var(--color-error)", color: "var(--color-error)" },
  quiet: { ...button, border: "1px solid var(--border-color)", color: "var(--text-secondary)" },
};
