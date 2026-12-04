/**
 * Commands, replies, state values or IR codes a device's config holds that
 * its driver does not take (`DeviceInfo.own_protocol_notes`, the server's
 * sentences): what they replace of the driver's and what they add. They run
 * over the driver's as they always have, and only a driver that takes them
 * gets an editor on this page (DeviceConfigEditors), so this note is the one
 * place the page shows them.
 *
 * Remove them takes those sections (`own_protocol_sections`, named by the
 * server) out of the device's settings after a confirm, and the device runs
 * its driver as written. It saves the rest of the device's settings as the
 * project holds them, as the page's other editors save.
 */
import { useState } from "react";
import { useProjectStore, syncDeviceConfig } from "../../store/projectStore";
import * as api from "../../api/restClient";
import { parseApiError } from "../../api/errors";
import { ConfirmDialog } from "../../components/shared/ConfirmDialog";
import { DeviceNoteBanner } from "./DeviceNoteBanner";

export function OwnProtocolBanner({
  deviceId,
  notes,
  sections,
  onRemoved,
}: {
  deviceId: string;
  notes: string[] | undefined;
  sections: string[] | undefined;
  /** They were removed: read the device again. */
  onRemoved: () => void;
}) {
  return (
    <DeviceNoteBanner testId="own-protocol-banner" lines={notes}>
      <RemoveOwnProtocol deviceId={deviceId} sections={sections ?? []} onRemoved={onRemoved} />
    </DeviceNoteBanner>
  );
}

/** The device's saved settings less ``sections``. */
function withoutSections(config: Record<string, unknown>, sections: string[]): Record<string, unknown> {
  return Object.fromEntries(Object.entries(config).filter(([key]) => !sections.includes(key)));
}

/** Remove them, its confirm and what a failed save said; nothing until the
 *  server names a section and the project holds the device's settings. */
function RemoveOwnProtocol({
  deviceId,
  sections,
  onRemoved,
}: {
  deviceId: string;
  sections: string[];
  onRemoved: () => void;
}) {
  const devices = useProjectStore((s) => s.project?.devices);
  const saved = devices?.find((d) => d.id === deviceId)?.config;
  const [asking, setAsking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!sections.length || !saved) return null;

  const remove = async () => {
    setAsking(false);
    const config = withoutSections(saved, sections);
    try {
      await api.updateDevice(deviceId, { config });
      await syncDeviceConfig(deviceId, config);
      setError(null);
      onRemoved();
    } catch (e) {
      setError(parseApiError(e));
    }
  };

  return (
    <div style={{ marginTop: "var(--space-xs)" }}>
      <button
        onClick={() => setAsking(true)}
        style={{
          padding: "var(--space-xs) var(--space-md)",
          borderRadius: "var(--border-radius)",
          background: "var(--bg-hover)",
          fontSize: "var(--font-size-sm)",
        }}
      >
        Remove them
      </button>
      {error && <div role="alert" style={{ color: "var(--color-error)", marginTop: 2 }}>{error}</div>}
      {asking && (
        <ConfirmDialog
          title="Remove them from this device?"
          message="The device will use its driver's commands and state values as written."
          confirmLabel="Remove"
          destructive
          onConfirm={remove}
          onCancel={() => setAsking(false)}
        />
      )}
    </div>
  );
}
