import { useState, useEffect, useCallback } from "react";
import { getTunnelPrefix } from "../api/restClient";
import { getIscAuthKey, saveIscAuthKey, type IscKeyState } from "../api/iscClient";
import { parseApiError } from "../api/errors";
import { SavedLoginField, type SavedLoginState } from "../components/shared/SavedLoginField";
import { copyToClipboard } from "../components/shared/clipboard";
import { generateRandomKey } from "../components/shared/randomKey";
import { showError } from "../store/toastStore";
import { SAVED_LOGIN } from "./devices/deviceLogins";
import {
  AlertTriangle,
  Network,
  Wifi,
  WifiOff,
  Plus,
  Trash2,
  Send,
  RefreshCw,
  Shield,
  Terminal,
} from "lucide-react";
import { ViewContainer } from "../components/layout/ViewContainer";
import { useProjectStore } from "../store/projectStore";
import { useConnectionStore } from "../store/connectionStore";

interface ISCStatus {
  enabled: boolean;
  // Only present when ISC is off. ISC runs behind two switches -- this
  // project's and the whole system's -- and the server says which one is down,
  // because the page used to tell everyone to save and reload the project even
  // when the project was never the problem.
  disabled_by?: "system" | "project" | "both" | "no_project" | "error";
  reason?: string;
  instance_id?: string;
  instance_name?: string;
  peer_count?: number;
  connected_count?: number;
  shared_patterns?: string[];
  auth_key_set?: boolean;
  /** Where the mesh key stands on this system. The key itself is never in
   *  the status: Show asks for it (`GET /api/isc/auth-key`). */
  auth_key?: IscKeyState;
  /** False when other systems cannot connect in: Settings > Network > Accept
   *  connections from is this computer only, or its adapter is missing.
   *  `accepts_peers_note` is then the sentence to show. */
  accepts_peers?: boolean;
  accepts_peers_note?: string;
}

interface ISCPeer {
  instance_id: string;
  name: string;
  host: string;
  port: number;
  version: string;
  connected: boolean;
  source: string;
  last_seen: number;
}

/** Where the mesh key stands: the system's own answer once it has given one;
 *  until then what the project says (a marker is "checking" until the system
 *  has been asked). */
function meshKeyState(server: IscKeyState | null, storedKey: string, answered: boolean): SavedLoginState {
  if (server) return server;
  if (storedKey === "") return "none";
  return storedKey !== SAVED_LOGIN || answered ? "saved" : "checking";
}

const KEY_STATES: readonly IscKeyState[] = ["saved", "needs_login", "none"];

/** The key's state in a status answer, or null when it holds none. */
function keyStateAnswer(statusRes: unknown): IscKeyState | null {
  const answer = (statusRes as { auth_key?: unknown } | null | undefined)?.auth_key;
  return KEY_STATES.find((known) => known === answer) ?? null;
}

/** The mesh key on this system. The project holds the "saved on this system"
 *  marker, never the key, and the page holds the key only while somebody has
 *  pressed Show (or has just saved a key Generate made). */
function useMeshKey(storedKey: string) {
  const [serverKeyState, setServerKeyState] = useState<IscKeyState | null>(null);
  const [keyStateAnswered, setKeyStateAnswered] = useState(false);
  const [shownKey, setShownKey] = useState<string | null>(null);
  const [showing, setShowing] = useState(false);
  const keyState = meshKeyState(serverKeyState, storedKey, keyStateAnswered);

  const applyKeyState = useCallback((statusRes: unknown) => {
    const answer = keyStateAnswer(statusRes);
    if (answer !== null) setServerKeyState(answer);
    setKeyStateAnswered(true);
  }, []);

  const readKeyState = useCallback(async () => {
    try {
      const res = await fetch(`${getTunnelPrefix()}/api/isc/status`).then((r) => r.json());
      applyKeyState(res);
    } catch (err) {
      console.warn("ISC status fetch failed:", err);
    }
  }, [applyKeyState]);

  // Read once whether ISC runs or not: the key is set before the mesh is
  // switched on, and after a restore it may not be saved here.
  useEffect(() => {
    void readKeyState();
  }, [readKeyState, storedKey]);

  useEffect(() => {
    if (keyState !== "saved") setShownKey(null);
  }, [keyState]);

  const handleShowKey = useCallback(async () => {
    setShowing(true);
    try {
      const key = await getIscAuthKey();
      // Gone since the page last asked: say what is there now instead.
      if (key === "") await readKeyState();
      else setShownKey(key);
    } catch (e) {
      showError(parseApiError(e));
    } finally {
      setShowing(false);
    }
  }, [readKeyState]);

  // A generated key stays shown with Copy once saved: it goes into the same
  // box on every other system in the mesh.
  const handleSaveKey = useCallback(async (value: string, generated: boolean) => {
    await saveIscAuthKey(value);
    setShownKey(null);
    await readKeyState();
    if (generated) setShownKey(value);
    await useProjectStore.getState().load?.();
  }, [readKeyState]);

  return { keyState, applyKeyState, shownKey, setShownKey, showing, handleShowKey, handleSaveKey };
}

type MeshKey = ReturnType<typeof useMeshKey>;

function MeshKeyCard({ meshKey }: { meshKey: MeshKey }) {
  const { keyState, shownKey, setShownKey, showing, handleShowKey, handleSaveKey } = meshKey;
  const [copied, setCopied] = useState(false);
  return (
    <div style={cardStyle}>
      <h3 style={sectionTitle}>
        <Shield size={14} style={{ marginRight: 6 }} />
        Authentication
      </h3>
      <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)", marginBottom: "var(--space-md)", lineHeight: 1.5 }}>
        Every system that shares state with this one needs the same key.
        Generate makes a strong one: save it here, then copy it into this
        box on each of the others.
      </div>
      {keyState === "none" && (
        <div style={{ fontSize: "var(--font-size-sm)", color: "var(--color-warning, #f59e0b)", marginBottom: "var(--space-sm)", lineHeight: 1.5 }}>
          No auth key set. ISC will reject all incoming connections until a key is configured.
        </div>
      )}

      <SavedLoginField
        label="Shared auth key"
        state={keyState}
        onSave={handleSaveKey}
        generate={generateRandomKey}
        placeholder="Shared auth key (required)"
        savedActions={
          <button type="button" onClick={handleShowKey} disabled={showing} style={textBtn}>
            {showing ? "Showing..." : "Show"}
          </button>
        }
        savedView={
          shownKey !== null ? (
            <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", flexWrap: "wrap" }}>
              <code aria-label="Shared auth key" style={{ ...codeStyle, wordBreak: "break-all" }}>
                {shownKey}
              </code>
              <button
                type="button"
                style={textBtn}
                onClick={async () => {
                  if (!(await copyToClipboard(shownKey))) return;
                  setCopied(true);
                  setTimeout(() => setCopied(false), 1500);
                }}
              >
                {copied ? "Copied" : "Copy"}
              </button>
              <button type="button" style={textBtn} onClick={() => setShownKey(null)}>
                Hide
              </button>
            </div>
          ) : undefined
        }
      />
    </div>
  );
}

export function ISCView() {
  const isc = useProjectStore((s) => s.project?.isc);
  const update = useProjectStore((s) => s.update);
  const liveState = useConnectionStore((s) => s.liveState);

  const [status, setStatus] = useState<ISCStatus>({ enabled: false });
  const [peers, setPeers] = useState<ISCPeer[]>([]);

  // Config editing
  const [newPattern, setNewPattern] = useState("");
  const [newPeer, setNewPeer] = useState("");
  const [peerError, setPeerError] = useState("");
  const [newCommand, setNewCommand] = useState("");
  // The mesh key. The project holds the "saved on this system" marker, never
  // the key, and the page holds the key only while somebody has pressed Show.
  const meshKey = useMeshKey(isc?.auth_key ?? "");
  const { applyKeyState } = meshKey;

  const fetchStatus = useCallback(async () => {
    try {
      const prefix = getTunnelPrefix();
      const [statusRes, peersRes] = await Promise.all([
        fetch(`${prefix}/api/isc/status`).then((r) => r.json()),
        fetch(`${prefix}/api/isc/instances`).then((r) => r.json()),
      ]);
      setStatus(statusRes);
      applyKeyState(statusRes);
      // The server answers {"instances": [...]}.
      setPeers(Array.isArray(peersRes?.instances) ? peersRes.instances : []);
    } catch (err) {
      console.warn("ISC status fetch failed:", err);
      setStatus({ enabled: false });
      setPeers([]);
    }
  }, [applyKeyState]);

  // Only poll when ISC is enabled in the project
  useEffect(() => {
    if (!isc?.enabled) return;
    fetchStatus();
    const interval = setInterval(fetchStatus, 3000);
    return () => clearInterval(interval);
  }, [fetchStatus, isc?.enabled]);

  const enabled = isc?.enabled ?? false;
  const sharedState = isc?.shared_state ?? [];
  const manualPeers = isc?.peers ?? [];
  const allowedCommands = isc?.allowed_remote_commands ?? [];

  const handleToggleEnabled = useCallback(() => {
    if (!isc) return;
    update({
      isc: { ...isc, enabled: !enabled },
    });
    useProjectStore.getState().debouncedSave();
  }, [isc, enabled, update]);

  const handleAddPattern = useCallback(() => {
    if (!isc || !newPattern.trim()) return;
    const pattern = newPattern.trim();
    if (sharedState.includes(pattern)) return;
    update({
      isc: { ...isc, shared_state: [...sharedState, pattern] },
    });
    setNewPattern("");
    useProjectStore.getState().debouncedSave();
  }, [isc, newPattern, sharedState, update]);

  const handleRemovePattern = useCallback(
    (pattern: string) => {
      if (!isc) return;
      update({
        isc: {
          ...isc,
          shared_state: sharedState.filter((p) => p !== pattern),
        },
      });
      useProjectStore.getState().debouncedSave();
    },
    [isc, sharedState, update]
  );

  const handleAddPeer = useCallback(() => {
    if (!isc || !newPeer.trim()) return;
    const addr = newPeer.trim();
    const m = addr.match(/^([\w.-]+)(?::(\d{1,5}))?$/);
    if (!m) {
      setPeerError("Enter a host or IP address, optionally with :port (e.g. 192.168.1.10:8080).");
      return;
    }
    if (m[2] !== undefined) {
      const port = Number(m[2]);
      if (port < 1 || port > 65535) {
        setPeerError("Port must be between 1 and 65535.");
        return;
      }
    }
    if (manualPeers.includes(addr)) {
      setPeerError("That peer is already in the list.");
      return;
    }
    setPeerError("");
    update({
      isc: { ...isc, peers: [...manualPeers, addr] },
    });
    setNewPeer("");
    useProjectStore.getState().debouncedSave();
  }, [isc, newPeer, manualPeers, update]);

  const handleRemovePeer = useCallback(
    (addr: string) => {
      if (!isc) return;
      update({
        isc: {
          ...isc,
          peers: manualPeers.filter((p) => p !== addr),
        },
      });
      useProjectStore.getState().debouncedSave();
    },
    [isc, manualPeers, update]
  );

  const handleAddCommand = useCallback(() => {
    if (!isc || !newCommand.trim()) return;
    const pattern = newCommand.trim();
    if (allowedCommands.includes(pattern)) return;
    update({
      isc: {
        ...isc,
        allowed_remote_commands: [...allowedCommands, pattern],
      },
    });
    setNewCommand("");
    useProjectStore.getState().debouncedSave();
  }, [isc, newCommand, allowedCommands, update]);

  const handleRemoveCommand = useCallback(
    (pattern: string) => {
      if (!isc) return;
      update({
        isc: {
          ...isc,
          allowed_remote_commands: allowedCommands.filter((p) => p !== pattern),
        },
      });
      useProjectStore.getState().debouncedSave();
    },
    [isc, allowedCommands, update]
  );


  const connectedCount = peers.filter((p) => p.connected).length;
  const iscEnabled = liveState["system.isc.enabled"] === true;

  return (
    <ViewContainer
      title="Inter-System Communication"
      actions={
        <button onClick={fetchStatus} style={headerBtnStyle} title="Refresh">
          <RefreshCw size={14} /> Refresh
        </button>
      }
    >
      <div style={{ display: "flex", gap: "var(--space-xl)", flexWrap: "wrap" }}>
        {/* Left column: Status + Peers */}
        <div style={{ flex: "1 1 400px", minWidth: 350 }}>
          {/* Status card */}
          <div style={cardStyle}>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: "var(--space-md)" }}>
              <h3 style={sectionTitle}>Status</h3>
              <label style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)", cursor: "pointer" }}>
                <span style={{ fontSize: "var(--font-size-sm)", color: "var(--text-secondary)" }}>
                  {enabled ? "Enabled" : "Disabled"}
                </span>
                <div
                  onClick={handleToggleEnabled}
                  style={{
                    width: 40,
                    height: 22,
                    borderRadius: 11,
                    background: enabled ? "var(--accent-bg)" : "var(--bg-hover)",
                    position: "relative",
                    cursor: "pointer",
                    transition: "background 0.2s",
                  }}
                >
                  <div
                    style={{
                      width: 18,
                      height: 18,
                      borderRadius: "50%",
                      background: "#fff",
                      position: "absolute",
                      top: 2,
                      left: enabled ? 20 : 2,
                      transition: "left 0.2s",
                    }}
                  />
                </div>
              </label>
            </div>

            {iscEnabled && status.enabled && status.accepts_peers === false && status.accepts_peers_note && (
              <div
                role="status"
                data-testid="isc-accepts-peers-note"
                style={{
                  display: "flex", gap: "var(--space-sm)", alignItems: "flex-start",
                  marginBottom: "var(--space-md)", fontSize: "var(--font-size-sm)",
                }}
              >
                <AlertTriangle size={14} style={{ color: "rgb(255, 152, 0)", flexShrink: 0, marginTop: 2 }} aria-hidden />
                <span>{status.accepts_peers_note}</span>
              </div>
            )}

            {iscEnabled && status.enabled ? (
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: "var(--space-sm)" }}>
                <div style={statBox}>
                  <div style={statLabel}>Instance ID</div>
                  <div style={statValue}>{status.instance_id?.slice(0, 8)}...</div>
                </div>
                <div style={statBox}>
                  <div style={statLabel}>Instance Name</div>
                  <div style={statValue}>{status.instance_name || "—"}</div>
                </div>
                <div style={statBox}>
                  <div style={statLabel}>Peers Discovered</div>
                  <div style={statValue}>{status.peer_count ?? 0}</div>
                </div>
                <div style={statBox}>
                  <div style={statLabel}>Connected</div>
                  <div style={{ ...statValue, color: connectedCount > 0 ? "#10b981" : "var(--text-muted)" }}>
                    {connectedCount}
                  </div>
                </div>
              </div>
            ) : (
              <div style={{ color: "var(--text-muted)", fontSize: "var(--font-size-sm)", lineHeight: 1.6 }}>
                {status.reason
                  ? status.reason
                  : enabled
                    ? "ISC is enabled in this project. Waiting for the server to report the mesh."
                    : "ISC is disabled. Enable it to discover and communicate with other OpenAVC instances on your network."}
                <br /><br />
                ISC allows multiple OpenAVC instances to share state, forward events,
                and send commands to each other. Use it for multi-room systems where
                rooms need to coordinate, like a "turn off all projectors" button
                or a lobby sensor triggering a hallway display.
              </div>
            )}
          </div>

          {/* Peer list */}
          <div style={cardStyle}>
            <h3 style={sectionTitle}>
              <Network size={14} style={{ marginRight: 6 }} />
              Discovered Peers ({peers.length})
            </h3>
            {peers.length === 0 ? (
              <div style={emptyText}>
                {iscEnabled
                  ? "No peers discovered yet. Other OpenAVC instances on the same network will appear here automatically."
                  : "Enable ISC to discover peers."}
              </div>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: "var(--space-xs)" }}>
                {peers.map((peer) => (
                  <div key={peer.instance_id} style={peerRow}>
                    <div style={{ display: "flex", alignItems: "center", gap: "var(--space-sm)" }}>
                      {peer.connected ? (
                        <Wifi size={16} style={{ color: "#10b981", flexShrink: 0 }} />
                      ) : (
                        <WifiOff size={16} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
                      )}
                      <div>
                        <div style={{ fontWeight: 500, fontSize: "var(--font-size-sm)" }}>
                          {peer.name || peer.instance_id.slice(0, 8)}
                        </div>
                        <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
                          {peer.host ? `${peer.host}:${peer.port}` : "inbound"}{" "}
                          · {peer.source}{" "}
                          · {peer.connected ? "connected" : "disconnected"}
                        </div>
                      </div>
                    </div>
                    <span
                      style={{
                        display: "inline-block",
                        width: 8,
                        height: 8,
                        borderRadius: "50%",
                        background: peer.connected ? "#10b981" : "#ef4444",
                        flexShrink: 0,
                      }}
                    />
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>

        {/* Right column: Configuration */}
        <div style={{ flex: "1 1 350px", minWidth: 300 }}>
          {/* Shared State Patterns */}
          <div style={cardStyle}>
            <h3 style={sectionTitle}>
              <Send size={14} style={{ marginRight: 6 }} />
              Shared State Patterns
            </h3>
            <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)", marginBottom: "var(--space-md)", lineHeight: 1.5 }}>
              Glob patterns for state keys to share with peers. For example,{" "}
              <code style={codeStyle}>device.projector1.*</code> shares all projector1
              state, and <code style={codeStyle}>var.*</code> shares all variables.
            </div>

            {sharedState.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 2, marginBottom: "var(--space-sm)" }}>
                {sharedState.map((pattern) => (
                  <div key={pattern} style={listItemStyle}>
                    <code style={codeStyle}>{pattern}</code>
                    <button
                      onClick={() => handleRemovePattern(pattern)}
                      style={iconBtn}
                      title="Remove pattern"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div style={{ display: "flex", gap: "var(--space-xs)" }}>
              <input
                style={fieldInput}
                value={newPattern}
                onChange={(e) => setNewPattern(e.target.value)}
                placeholder="e.g. device.projector1.* or var.*"
                autoComplete="off"
                onKeyDown={(e) => e.key === "Enter" && handleAddPattern()}
              />
              <button onClick={handleAddPattern} style={btnSmall} disabled={!newPattern.trim()}>
                <Plus size={14} />
              </button>
            </div>
          </div>

          {/* Manual Peers */}
          <div style={cardStyle}>
            <h3 style={sectionTitle}>
              <Network size={14} style={{ marginRight: 6 }} />
              Manual Peers
            </h3>
            <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)", marginBottom: "var(--space-md)", lineHeight: 1.5 }}>
              Add peers by IP address for cross-subnet setups where mDNS
              auto-discovery doesn't reach.
            </div>

            {manualPeers.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 2, marginBottom: "var(--space-sm)" }}>
                {manualPeers.map((addr) => (
                  <div key={addr} style={listItemStyle}>
                    <code style={codeStyle}>{addr}</code>
                    <button
                      onClick={() => handleRemovePeer(addr)}
                      style={iconBtn}
                      title="Remove peer"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div style={{ display: "flex", gap: "var(--space-xs)" }}>
              <input
                style={fieldInput}
                value={newPeer}
                onChange={(e) => {
                  setNewPeer(e.target.value);
                  if (peerError) setPeerError("");
                }}
                placeholder="e.g. 192.168.1.10:8080"
                autoComplete="off"
                onKeyDown={(e) => e.key === "Enter" && handleAddPeer()}
              />
              <button onClick={handleAddPeer} style={btnSmall} disabled={!newPeer.trim()}>
                <Plus size={14} />
              </button>
            </div>
            {peerError && (
              <div style={{ fontSize: 11, color: "var(--danger, #ef4444)", marginTop: "var(--space-xs)" }}>
                {peerError}
              </div>
            )}
          </div>

          {/* Remote Command Allowlist */}
          <div style={cardStyle}>
            <h3 style={sectionTitle}>
              <Terminal size={14} style={{ marginRight: 6 }} />
              Remote Command Allowlist
            </h3>
            <div style={{ fontSize: "var(--font-size-sm)", color: "var(--text-muted)", marginBottom: "var(--space-md)", lineHeight: 1.5 }}>
              Device commands a peer is allowed to run on this instance. Patterns
              match <code style={codeStyle}>device_id.command</code>. For example,{" "}
              <code style={codeStyle}>projector1.*</code> allows every projector1
              command, <code style={codeStyle}>*.power_off</code> allows power_off
              on any device, and <code style={codeStyle}>*</code> allows all.
            </div>
            {allowedCommands.length === 0 && (
              <div style={{ fontSize: "var(--font-size-sm)", color: "var(--color-warning, #f59e0b)", marginBottom: "var(--space-sm)", lineHeight: 1.5 }}>
                No commands allowed. Peers can share state and events but cannot
                control any device here until you add a pattern.
              </div>
            )}

            {allowedCommands.length > 0 && (
              <div style={{ display: "flex", flexDirection: "column", gap: 2, marginBottom: "var(--space-sm)" }}>
                {allowedCommands.map((pattern) => (
                  <div key={pattern} style={listItemStyle}>
                    <code style={codeStyle}>{pattern}</code>
                    <button
                      onClick={() => handleRemoveCommand(pattern)}
                      style={iconBtn}
                      title="Remove pattern"
                    >
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            )}

            <div style={{ display: "flex", gap: "var(--space-xs)" }}>
              <input
                style={fieldInput}
                value={newCommand}
                onChange={(e) => setNewCommand(e.target.value)}
                placeholder="e.g. projector1.* or *.power_off"
                autoComplete="off"
                onKeyDown={(e) => e.key === "Enter" && handleAddCommand()}
              />
              <button onClick={handleAddCommand} style={btnSmall} disabled={!newCommand.trim()}>
                <Plus size={14} />
              </button>
            </div>
          </div>

          <MeshKeyCard meshKey={meshKey} />
        </div>
      </div>
    </ViewContainer>
  );
}

// --- Styles ---

const headerBtnStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  gap: "var(--space-xs)",
  padding: "var(--space-xs) var(--space-md)",
  borderRadius: "var(--border-radius)",
  background: "var(--bg-hover)",
  color: "var(--text-secondary)",
  fontSize: "var(--font-size-sm)",
  border: "none",
  cursor: "pointer",
};

const cardStyle: React.CSSProperties = {
  background: "var(--bg-surface)",
  border: "1px solid var(--border-color)",
  borderRadius: "var(--border-radius)",
  padding: "var(--space-lg)",
  marginBottom: "var(--space-md)",
};

const sectionTitle: React.CSSProperties = {
  fontSize: "var(--font-size-sm)",
  color: "var(--text-secondary)",
  textTransform: "uppercase",
  letterSpacing: "0.5px",
  fontWeight: 600,
  margin: 0,
  display: "flex",
  alignItems: "center",
};

const statBox: React.CSSProperties = {
  padding: "var(--space-sm)",
  background: "var(--bg-primary)",
  borderRadius: "var(--border-radius)",
};

const statLabel: React.CSSProperties = {
  fontSize: 10,
  color: "var(--text-muted)",
  textTransform: "uppercase",
  letterSpacing: "0.5px",
  marginBottom: 2,
};

const statValue: React.CSSProperties = {
  fontSize: "var(--font-size-md)",
  fontWeight: 600,
  fontFamily: "var(--font-mono)",
};

const emptyText: React.CSSProperties = {
  fontSize: "var(--font-size-sm)",
  color: "var(--text-muted)",
  fontStyle: "italic",
  lineHeight: 1.5,
};

const peerRow: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  padding: "var(--space-sm) var(--space-md)",
  background: "var(--bg-primary)",
  borderRadius: "var(--border-radius)",
};

const codeStyle: React.CSSProperties = {
  fontFamily: "var(--font-mono)",
  fontSize: "var(--font-size-sm)",
  color: "var(--accent)",
};

const listItemStyle: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "space-between",
  padding: "var(--space-xs) var(--space-sm)",
  background: "var(--bg-primary)",
  borderRadius: "var(--border-radius)",
};

const fieldInput: React.CSSProperties = {
  flex: 1,
  padding: "4px 8px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
};

const btnSmall: React.CSSProperties = {
  display: "flex",
  alignItems: "center",
  justifyContent: "center",
  padding: "4px 8px",
  borderRadius: "var(--border-radius)",
  background: "var(--accent-bg)",
  color: "#fff",
  fontSize: "var(--font-size-sm)",
  border: "none",
  cursor: "pointer",
};

const textBtn: React.CSSProperties = {
  padding: "2px var(--space-sm)",
  borderRadius: "var(--border-radius)",
  background: "var(--bg-hover)",
  fontSize: "var(--font-size-sm)",
  border: "none",
  cursor: "pointer",
};

const iconBtn: React.CSSProperties = {
  display: "flex",
  padding: 4,
  borderRadius: "var(--border-radius)",
  background: "transparent",
  color: "var(--text-muted)",
  border: "none",
  cursor: "pointer",
};
