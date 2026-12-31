import { useState, useEffect } from "react";
import { Search, Trash2, Pencil, Copy, Code, Download } from "lucide-react";
import { useDriverBuilderStore } from "../../store/driverBuilderStore";
import { useProjectStore } from "../../store/projectStore";
import { useNavigationStore } from "../../store/navigationStore";
import { useConnectionStore } from "../../store/connectionStore";
import { parseApiError } from "../../api/errors";
import * as api from "../../api/restClient";
import { useCollectionsStore } from "../../store/collectionsStore";
import { DriverCollectionsSection } from "../collections/DriverCollectionsSection";
import { useDriverExport } from "../collections/useDriverExport";
import { InlineError } from "../shared/InlineError";
import { DriverInUseNotice } from "../shared/DriverInUseNotice";
import { PartOfPlugin } from "../shared/PartOfPlugin";
import { devicesOnDriver, openDevice, type DeviceOnDriver } from "../shared/driverInUse";
import {
  driverUpdates,
  installableCount,
  type CatalogUpdate,
} from "../shared/catalogUpdates";
import {
  UpdateAvailableLine,
  UpdatesAvailableCount,
} from "../shared/CatalogUpdateControls";
import { DriverListRow, LoadNotes } from "./DriverListRow";
import { listedDrivers } from "./installedDriverList";
import type {
  ChildEntityStateVarDef,
  ChildEntityTypeSchema,
  DeviceSettingDef,
  DriverInfo,
  InstalledDriver,
} from "../../api/types";
import { booleanWord, valueText } from "../shared/booleanWords";
import { matchesSearch } from "../shared/searchWords";


/** Whether the list shows a driver for what is in the search box: every word
 *  typed appears in its name, manufacturer or category, wherever each one is,
 *  so "brindle switch" finds "Brindle Network Switch" (the search rule,
 *  `shared/searchWords`). Nothing typed lists all. */
export function driverMatchesSearch(
  driver: { name: string; manufacturer: string; category: string },
  query: string,
): boolean {
  return matchesSearch([driver.name, driver.manufacturer, driver.category], query);
}

const headerBtnStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-xs)",
  padding: "var(--space-xs) var(--space-md)",
  borderRadius: "var(--border-radius, var(--radius))",
  background: "var(--bg-hover)",
  fontSize: "var(--font-size-sm)",
  cursor: "pointer",
};

const CATEGORY_COLORS: Record<string, string> = {
  projector: "#e74c3c",
  display: "#3498db",
  switcher: "#9b59b6",
  audio: "#2ecc71",
  camera: "#e67e22",
  lighting: "#f1c40f",
  video: "#1abc9c",
  utility: "#95a5a6",
};

interface InstalledDriversViewProps {
  /** Switch DriverPanel viewTab to "create" with this driver loaded in the editor. */
  onOpenInBuilder?: (driverId: string) => void;
  /** Duplicate a built-in driver into the user repo and switch to the editor. */
  onCustomizeCopy?: (driverId: string) => Promise<void> | void;
  /** Switch DriverPanel viewTab to "browse-community" — wired by the parent. */
  onBrowseCommunity?: () => void;
}

export function InstalledDriversView({
  onOpenInBuilder,
  onCustomizeCopy,
  onBrowseCommunity,
}: InstalledDriversViewProps = {}) {
  const registeredDrivers = useDriverBuilderStore((s) => s.registeredDrivers);
  const installedDrivers = useDriverBuilderStore((s) => s.installedDrivers);
  const definitions = useDriverBuilderStore((s) => s.definitions);
  const loadRegisteredDrivers = useDriverBuilderStore((s) => s.loadRegisteredDrivers);
  const loadInstalledDrivers = useDriverBuilderStore((s) => s.loadInstalledDrivers);
  const loadDefinitions = useDriverBuilderStore((s) => s.loadDefinitions);
  const uninstallDriver = useDriverBuilderStore((s) => s.uninstallDriver);
  const communityDrivers = useDriverBuilderStore((s) => s.communityDrivers);
  const loadCommunityDrivers = useDriverBuilderStore((s) => s.loadCommunityDrivers);
  const updatingDriverIds = useDriverBuilderStore((s) => s.updatingDriverIds);
  const runningVersion = useConnectionStore(
    (s) => String(s.liveState["system.version"] ?? ""),
  );
  const devices = useProjectStore((s) => s.project?.devices);
  const navigateTo = useNavigationStore((s) => s.navigateTo);
  const selectedId = useDriverBuilderStore((s) => s.installedDriverId);
  const setSelectedId = useDriverBuilderStore((s) => s.setInstalledDriverId);

  const exporting = useDriverExport();
  const [searchQuery, setSearchQuery] = useState("");
  const [confirmUninstall, setConfirmUninstall] = useState(false);
  const [uninstalling, setUninstalling] = useState(false);
  const [uninstallError, setUninstallError] = useState<string | null>(null);
  const [updateErrors, setUpdateErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    loadRegisteredDrivers();
    loadInstalledDrivers();
    loadDefinitions();
    // The catalog, for which installed drivers have a newer version. Offline
    // it comes back empty and no update is shown.
    loadCommunityDrivers();
  }, [loadRegisteredDrivers, loadInstalledDrivers, loadDefinitions, loadCommunityDrivers]);

  // Reset confirm/error state when selection changes
  useEffect(() => {
    setConfirmUninstall(false);
    setUninstallError(null);
  }, [selectedId]);

  const installedIdSet = new Set(installedDrivers.map((d) => d.id));
  const installedById = new Map<string, InstalledDriver>(
    installedDrivers.map((d) => [d.id, d])
  );
  const definitionById = new Map(definitions.map((d) => [d.id, d]));
  const updates = driverUpdates(installedDrivers, communityDrivers, runningVersion);
  const listed = listedDrivers(registeredDrivers, installedDrivers, communityDrivers);
  // Counted over the drivers this list shows, so the count and the rows with
  // an Update button agree.
  const listedUpdates = new Map(
    listed.drivers.filter((d) => updates.has(d.id)).map((d) => [d.id, updates.get(d.id)!]),
  );

  const filteredDrivers = listed.drivers.filter((d) => driverMatchesSearch(d, searchQuery));

  const selectedDriver =
    registeredDrivers.find((d) => d.id === selectedId)
    ?? listed.drivers.find((d) => d.id === selectedId)
    ?? null;
  const canUninstall = selectedId ? installedIdSet.has(selectedId) : false;
  const selectedInstalled = selectedId ? installedById.get(selectedId) ?? null : null;
  const selectedDefinition = selectedId ? definitionById.get(selectedId) ?? null : null;
  const isPython = selectedInstalled?.format === "python";
  const isBuiltin = selectedDefinition?.source === "builtin"
    || (!selectedInstalled && !!selectedDefinition);

  const devicesUsingDriver = selectedDriver ? devicesOnDriver(devices, selectedDriver.id) : [];

  const handleOpenInCodeEditor = (driverId: string, filename?: string) => {
    navigateTo("scripts", {
      type: "python_driver",
      id: driverId,
      detail: filename ? `file:${filename}` : undefined,
    });
  };

  // Selects the driver too, so its page shows the update finishing and any
  // refusal in full.
  const handleUpdate = async (update: CatalogUpdate) => {
    setSelectedId(update.id);
    setUpdateErrors((prev) => {
      const next = { ...prev };
      delete next[update.id];
      return next;
    });
    try {
      await useDriverBuilderStore
        .getState()
        .updateDriver(update.id, update.fileUrl, update.minPlatformVersion);
    } catch (e) {
      setUpdateErrors((prev) => ({ ...prev, [update.id]: parseApiError(e) }));
    }
  };

  const handleExport = (id: string) => void exporting.start({
    id,
    save: (withCollections) => (isPython
      ? api.downloadDriverBundle(id, withCollections)
      : useDriverBuilderStore.getState().exportDriver(id, withCollections)),
  });

  const handleUninstall = async () => {
    if (!selectedDriver) return;
    setUninstalling(true);
    setUninstallError(null);
    try {
      await uninstallDriver(selectedDriver.id);
      setSelectedId(null);
      setConfirmUninstall(false);
    } catch (e) {
      setUninstallError(parseApiError(e));
      setConfirmUninstall(false);
    } finally {
      setUninstalling(false);
    }
  };

  return (
    <div style={{ display: "flex", flex: 1, minHeight: 0 }}>
      {/* Left sidebar */}
      <div
        style={{
          width: 260,
          borderRight: "1px solid var(--border-color)",
          display: "flex",
          flexDirection: "column",
        }}
      >
        {/* Search */}
        <div style={{ padding: "var(--space-sm)", borderBottom: "1px solid var(--border-color)" }}>
          <div style={{ position: "relative" }}>
            <Search
              size={14}
              style={{
                position: "absolute",
                left: 8,
                top: "50%",
                transform: "translateY(-50%)",
                color: "var(--text-muted)",
              }}
            />
            <input
              type="text"
              placeholder="Search drivers..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              style={{ width: "100%", paddingLeft: 28, fontSize: "var(--font-size-sm)" }}
            />
          </div>
        </div>

        <UpdatesAvailableCount count={installableCount(listedUpdates)} />

        {/* Driver list */}
        <div style={{ flex: 1, overflowY: "auto" }}>
          {filteredDrivers.length === 0 ? (
            <div
              style={{
                padding: "var(--space-lg)",
                textAlign: "center",
                color: "var(--text-muted)",
                fontSize: "var(--font-size-sm)",
                lineHeight: 1.5,
              }}
            >
              {searchQuery ? (
                "No drivers match your search."
              ) : (
                <>
                  No drivers in the catalog yet.
                  {onBrowseCommunity && (
                    <>
                      <br />
                      <button
                        onClick={onBrowseCommunity}
                        style={{
                          marginTop: "var(--space-sm)",
                          padding: "var(--space-xs) var(--space-md)",
                          borderRadius: "var(--border-radius, var(--radius))",
                          background: "var(--accent-bg)",
                          color: "var(--text-on-accent)",
                          fontSize: "var(--font-size-sm)",
                          cursor: "pointer",
                        }}
                      >
                        Browse Community
                      </button>
                    </>
                  )}
                </>
              )}
            </div>
          ) : (
            filteredDrivers.map((d) => (
              <DriverListRow
                key={d.id}
                driver={d}
                selected={selectedId === d.id}
                notLoaded={listed.notLoaded.has(d.id)}
                python={installedById.get(d.id)?.format === "python"}
                update={updates.get(d.id)}
                updating={updatingDriverIds.has(d.id)}
                onSelect={() => setSelectedId(d.id)}
                onUpdate={handleUpdate}
              />
            ))
          )}
        </div>

        <div
          style={{
            padding: "var(--space-sm)",
            borderTop: "1px solid var(--border-color)",
            fontSize: "var(--font-size-xs)",
            color: "var(--text-muted)",
            textAlign: "center",
          }}
        >
          {filteredDrivers.length} driver{filteredDrivers.length !== 1 ? "s" : ""}
        </div>
      </div>

      {/* Right detail panel */}
      <div style={{ flex: 1, overflowY: "auto", padding: "var(--space-lg)" }}>
        {selectedDriver ? (
          <>
            <LoadNotes driverId={selectedDriver.id} notLoaded={listed.notLoaded.has(selectedDriver.id)} installed={installedById.get(selectedDriver.id)} />
            <DriverDetailPanel
              driver={selectedDriver}
              installed={selectedInstalled}
              isPython={isPython}
              isBuiltin={isBuiltin}
              canUninstall={canUninstall}
              devicesUsingDriver={devicesUsingDriver}
              confirmUninstall={confirmUninstall}
              uninstalling={uninstalling}
              uninstallError={uninstallError}
              canOpenInBuilder={!!onOpenInBuilder && !isPython && !!selectedDefinition}
              onOpenInBuilder={
                onOpenInBuilder ? () => onOpenInBuilder(selectedDriver.id) : undefined
              }
              onCustomizeCopy={
                onCustomizeCopy ? () => onCustomizeCopy(selectedDriver.id) : undefined
              }
              onOpenInCodeEditor={
                isPython
                  ? () => handleOpenInCodeEditor(selectedDriver.id, selectedInstalled?.filename)
                  : undefined
              }
              onExport={selectedInstalled ? () => handleExport(selectedDriver.id) : undefined}
              onRequestUninstall={() => {
                setUninstallError(null);
                setConfirmUninstall(true);
              }}
              onConfirmUninstall={handleUninstall}
              onCancelUninstall={() => setConfirmUninstall(false)}
              onDismissUninstallError={() => setUninstallError(null)}
              update={updates.get(selectedDriver.id) ?? null}
              updating={updatingDriverIds.has(selectedDriver.id)}
              updateError={updateErrors[selectedDriver.id] ?? null}
              onUpdate={handleUpdate}
              onDismissUpdateError={() =>
                setUpdateErrors((prev) => {
                  const next = { ...prev };
                  delete next[selectedDriver.id];
                  return next;
                })
              }
            />
          </>
        ) : (
          <div
            style={{
              textAlign: "center",
              padding: "var(--space-xl)",
              color: "var(--text-muted)",
            }}
          >
            <p>Select a driver from the list to view its details.</p>
            <p style={{ fontSize: "var(--font-size-sm)", marginTop: "var(--space-sm)" }}>
              You can see help text, configuration properties, commands, and uninstall drivers you no longer need.
            </p>
          </div>
        )}
        {exporting.asking}
      </div>
    </div>
  );
}


export function DriverDetailPanel({
  driver,
  installed,
  isPython,
  isBuiltin,
  canUninstall,
  devicesUsingDriver,
  confirmUninstall,
  uninstalling,
  uninstallError,
  canOpenInBuilder,
  onOpenInBuilder,
  onCustomizeCopy,
  onOpenInCodeEditor,
  onExport,
  onRequestUninstall,
  onConfirmUninstall,
  onCancelUninstall,
  onDismissUninstallError,
  update = null,
  updating = false,
  updateError = null,
  onUpdate,
  onDismissUpdateError,
}: {
  driver: DriverInfo;
  installed: InstalledDriver | null;
  isPython: boolean;
  isBuiltin: boolean;
  canUninstall: boolean;
  devicesUsingDriver: DeviceOnDriver[];
  confirmUninstall: boolean;
  uninstalling: boolean;
  uninstallError: string | null;
  canOpenInBuilder: boolean;
  onOpenInBuilder?: () => void;
  onCustomizeCopy?: () => void;
  onOpenInCodeEditor?: () => void;
  /** Save the driver as a file; unset for one that is not this system's own. */
  onExport?: () => void;
  onRequestUninstall: () => void;
  onConfirmUninstall: () => void;
  onCancelUninstall: () => void;
  onDismissUninstallError: () => void;
  /** A newer catalog version of this driver, when there is one. */
  update?: CatalogUpdate | null;
  updating?: boolean;
  updateError?: string | null;
  onUpdate?: (update: CatalogUpdate) => void;
  onDismissUpdateError?: () => void;
}) {
  const help = driver.help;
  const configSchema = driver.config_schema || {};
  const commands = driver.commands || {};
  const stateVars = driver.state_variables || {};
  const deviceSettings = driver.device_settings || {};
  const childTypes = driver.child_entity_types || {};
  const inUse = devicesUsingDriver.length > 0;
  const collections = useCollectionsStore((s) => s.drivers.find((one) => one.driver === driver.id)?.collections.length ?? 0);

  return (
    <div>
      {/* Header */}
      <div style={{ marginBottom: "var(--space-lg)" }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            gap: "var(--space-md)",
            flexWrap: "wrap",
          }}
        >
          <h2 style={{ margin: 0, fontSize: "1.25rem", flex: 1 }}>{driver.name}</h2>
          {/* Edit / Customize / Code editor actions */}
          {!confirmUninstall && (
            <>
              {isPython && onOpenInCodeEditor && (
                <button
                  onClick={onOpenInCodeEditor}
                  title="Open this Python driver in the Code Editor"
                  style={headerBtnStyle}
                >
                  <Code size={14} /> Open in Code Editor
                </button>
              )}
              {!isPython && canOpenInBuilder && !isBuiltin && onOpenInBuilder && (
                <button
                  onClick={onOpenInBuilder}
                  title="Open this driver in the Driver Builder"
                  style={headerBtnStyle}
                >
                  <Pencil size={14} /> Open in Builder
                </button>
              )}
              {!isPython && isBuiltin && onCustomizeCopy && (
                <button
                  onClick={onCustomizeCopy}
                  title="Built-in drivers can't be edited in place. Clones to your library so you can customize."
                  style={headerBtnStyle}
                >
                  <Copy size={14} /> Customize a Copy
                </button>
              )}
              {onExport && (
                <button onClick={onExport} title="Save this driver as a file, for another system" style={headerBtnStyle}>
                  <Download size={14} /> Export
                </button>
              )}
            </>
          )}
          {canUninstall && (
            confirmUninstall ? (
              <div style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
                <span style={{ fontSize: "var(--font-size-sm)", color: "var(--color-error, var(--danger))" }}>
                  {collections > 0 ? `Uninstall this driver and its ${collections === 1 ? "collection" : `${collections} collections`}?` : "Uninstall this driver?"}
                </span>
                <button
                  onClick={onConfirmUninstall}
                  disabled={uninstalling}
                  style={{
                    padding: "var(--space-xs) var(--space-md)",
                    borderRadius: "var(--border-radius, var(--radius))",
                    background: "var(--color-error, var(--danger))",
                    color: "#fff",
                    fontSize: "var(--font-size-sm)",
                    opacity: uninstalling ? 0.6 : 1,
                  }}
                >
                  {uninstalling ? "Uninstalling..." : "Yes, Uninstall"}
                </button>
                <button
                  onClick={onCancelUninstall}
                  disabled={uninstalling}
                  style={{
                    padding: "var(--space-xs) var(--space-md)",
                    borderRadius: "var(--border-radius, var(--radius))",
                    background: "var(--bg-hover)",
                    fontSize: "var(--font-size-sm)",
                  }}
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                onClick={onRequestUninstall}
                disabled={inUse}
                title={
                  inUse
                    ? "Devices use this driver. Choose another driver for each one first."
                    : "Removes the driver file. You can reinstall from Browse Community."
                }
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--space-xs)",
                  padding: "var(--space-xs) var(--space-md)",
                  borderRadius: "var(--border-radius, var(--radius))",
                  background: "var(--bg-hover)",
                  color: inUse ? "var(--text-muted)" : "var(--color-error, var(--danger))",
                  fontSize: "var(--font-size-sm)",
                  cursor: inUse ? "not-allowed" : "pointer",
                  opacity: inUse ? 0.6 : 1,
                }}
              >
                <Trash2 size={14} /> Uninstall
              </button>
            )
          )}
          <PartOfPlugin plugin={driver.plugin} />
        </div>
        <div
          style={{
            display: "flex",
            gap: "var(--space-sm)",
            alignItems: "center",
            marginTop: "var(--space-xs)",
            fontSize: "var(--font-size-sm)",
            color: "var(--text-muted)",
          }}
        >
          <span>{driver.manufacturer}</span>
          {driver.version && <span>&middot; v{driver.version}</span>}
          {driver.author && <span>&middot; {driver.author}</span>}
          {installed?.filename && (
            <span style={{ fontFamily: "var(--font-mono)", fontSize: 11 }}>
              &middot; {installed.filename}
            </span>
          )}
        </div>
        <div style={{ display: "flex", gap: "var(--space-xs)", marginTop: "var(--space-sm)" }}>
          {driver.category && (
            <span
              style={{
                fontSize: "var(--font-size-xs)",
                padding: "2px 8px",
                borderRadius: "var(--radius)",
                background: CATEGORY_COLORS[driver.category] || "#95a5a6",
                color: "#fff",
              }}
            >
              {driver.category}
            </span>
          )}
        </div>

        {update && onUpdate && (
          <UpdateAvailableLine
            update={update}
            updating={updating}
            onUpdate={() => onUpdate(update)}
            style={{ marginTop: "var(--space-sm)" }}
          />
        )}
        <InlineError
          message={updateError ? `Update failed: ${updateError}` : null}
          onDismiss={onDismissUpdateError}
          style={{ marginTop: "var(--space-sm)" }}
        />

        {/* Uninstall error / in-use warning live next to the action */}
        <InlineError
          message={uninstallError}
          onDismiss={onDismissUninstallError}
          style={{ marginTop: "var(--space-sm)" }}
        />
        {canUninstall && inUse && !uninstallError && (
          <div style={{ marginTop: "var(--space-sm)" }}>
            <DriverInUseNotice
              devices={devicesUsingDriver}
              action="uninstall"
              onOpenDevice={openDevice}
            />
          </div>
        )}
      </div>

      {/* Overview */}
      {(help?.overview || driver.description) && (
        <Section title="Overview">
          <p style={{ margin: 0, lineHeight: 1.6 }}>
            {help?.overview || driver.description}
          </p>
        </Section>
      )}

      <Section title="Collections">
        <DriverCollectionsSection driver={driver} installed={installed} />
      </Section>

      {/* Setup instructions */}
      {help?.setup && (
        <Section title="Setup Instructions">
          <pre
            style={{
              margin: 0,
              whiteSpace: "pre-wrap",
              fontFamily: "inherit",
              lineHeight: 1.6,
              color: "var(--text-muted)",
            }}
          >
            {help.setup}
          </pre>
        </Section>
      )}

      {/* Configuration */}
      {Object.keys(configSchema).length > 0 && (
        <Section title="Configuration">
          <table
            style={{
              width: "100%",
              borderCollapse: "collapse",
              fontSize: "var(--font-size-sm)",
            }}
          >
            <thead>
              <tr style={{ borderBottom: "1px solid var(--border-color)" }}>
                <th style={{ textAlign: "left", padding: "4px 8px" }}>Property</th>
                <th style={{ textAlign: "left", padding: "4px 8px" }}>Type</th>
                <th style={{ textAlign: "left", padding: "4px 8px" }}>Default</th>
                <th style={{ textAlign: "left", padding: "4px 8px" }}>Required</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(configSchema).map(([key, schema]) => {
                const s = schema as Record<string, unknown>;
                return (
                  <tr key={key} style={{ borderBottom: "1px solid var(--border-color)" }}>
                    <td style={{ padding: "4px 8px", fontWeight: 500 }}>
                      {(s.label as string) || key}
                    </td>
                    <td style={{ padding: "4px 8px", color: "var(--text-muted)" }}>
                      {(s.type as string) || "string"}
                    </td>
                    <td style={{ padding: "4px 8px", color: "var(--text-muted)" }}>
                      {valueText(s.default, "\u2014")}
                    </td>
                    <td style={{ padding: "4px 8px", color: "var(--text-muted)" }}>
                      {booleanWord(Boolean(s.required))}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </Section>
      )}

      {/* Commands */}
      {Object.keys(commands).length > 0 && (
        <Section title="Commands">
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {Object.entries(commands).map(([key, cmd]) => {
              const c = cmd as Record<string, unknown>;
              return (
                <div key={key} style={{ fontSize: "var(--font-size-sm)" }}>
                  <span style={{ fontWeight: 500 }}>{(c.label as string) || key}</span>
                  {typeof c.help === "string" && (
                    <span style={{ color: "var(--text-muted)", marginLeft: "var(--space-sm)" }}>
                      {c.help}
                    </span>
                  )}
                </div>
              );
            })}
          </div>
        </Section>
      )}

      {/* State Variables */}
      {Object.keys(stateVars).length > 0 && (
        <Section title="State Variables">
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {Object.entries(stateVars).map(([key, sv]) => {
              const s = sv as Record<string, unknown>;
              return (
                <VarRow
                  key={key}
                  label={(s.label as string) || key}
                  type={(s.type as string) || "string"}
                />
              );
            })}
          </div>
        </Section>
      )}

      {/* Device Settings — values written to and polled from the hardware */}
      {Object.keys(deviceSettings).length > 0 && (
        <Section title="Device Settings">
          <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
            {Object.entries(deviceSettings).map(([key, def]) => {
              const s = def as DeviceSettingDef;
              return <VarRow key={key} label={s.label || key} type={s.type || "string"} />;
            })}
          </div>
        </Section>
      )}

      {/* One section per child roster, titled with whatever the driver calls
          it — Encoders, Decoders, Outlets, Zones, Video Walls, Dry Contacts.
          There are 43 different plural labels across the catalog and only two
          of them are "Channels", so there is no umbrella heading that would be
          true of all of them. */}
      {Object.entries(childTypes).map(([ctype, def]) => {
        const t = def as ChildEntityTypeSchema;
        const vars = t.state_variables || {};
        return (
          <Section key={ctype} title={t.label_plural || t.label || ctype}>
            {t.dynamic ? (
              // A dynamic type's controls are read off the hardware at connect
              // time, so the driver declares none to list here.
              <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}>
                Read from the device when it connects.
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
                {Object.entries(vars).map(([key, sv]) => {
                  const s = sv as ChildEntityStateVarDef;
                  return <VarRow key={key} label={s.label || key} type={s.type || "string"} />;
                })}
              </div>
            )}
          </Section>
        );
      })}

    </div>
  );
}


function VarRow({ label, type }: { label: string; type: string }) {
  return (
    <div style={{ fontSize: "var(--font-size-sm)" }}>
      <span style={{ fontWeight: 500 }}>{label}</span>
      <span style={{ color: "var(--text-muted)", marginLeft: "var(--space-sm)" }}>
        ({type})
      </span>
    </div>
  );
}


function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <div style={{ marginBottom: "var(--space-lg)" }}>
      <h3
        style={{
          margin: "0 0 var(--space-sm) 0",
          fontSize: "var(--font-size-sm)",
          fontWeight: 600,
          textTransform: "uppercase",
          letterSpacing: "0.05em",
          color: "var(--text-muted)",
        }}
      >
        {title}
      </h3>
      {children}
    </div>
  );
}
