/**
 * Simulator store — manages devices, WebSocket connection, and protocol log.
 */

import { useCallback, useEffect, useRef, useState } from "react";
import type { CapacityInfo, DeviceInfo, LogEntry, SingleClientInfo } from "./api";
import { BASE, fetchDevices, fetchLog } from "./api";
import { mergeStoredLog } from "./protocolLog";
import { authSubprotocols } from "./session";

// ── WebSocket singleton ──

let ws: WebSocket | null = null;
let wsListeners: Array<(msg: WsMessage) => void> = [];
let connectionListeners: Array<(connected: boolean) => void> = [];
let everConnected = false;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
let consumerCount = 0;

interface WsMessage {
  type: "state" | "error" | "protocol" | "capacity" | "single_client" | "controls";
  timestamp: number;
  device_id?: string;
  [key: string]: unknown;
}

/** Send `msg` on the socket now; answers whether it left. */
export function sendIfOpen(msg: Record<string, unknown>): boolean {
  if (ws?.readyState !== WebSocket.OPEN) return false;
  ws.send(JSON.stringify(msg));
  return true;
}

function connectWs() {
  if (ws && ws.readyState <= 1) return;

  // Cancel any pending reconnect so timers can't stack (e.g. under StrictMode
  // double-invoke, or if connectWs is called while a reconnect is queued).
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }

  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  // BASE carries the mount prefix when the main server is proxying this UI
  // (see api.ts); it is "" when the simulator serves it directly on :19500.
  const url = `${proto}//${window.location.host}${BASE}/ws`;
  const protocols = authSubprotocols();
  ws = protocols ? new WebSocket(url, protocols) : new WebSocket(url);

  ws.onopen = () => {
    everConnected = true;
    for (const l of connectionListeners) l(true);
  };

  ws.onmessage = (event) => {
    try {
      const msg = JSON.parse(event.data) as WsMessage;
      for (const listener of wsListeners) {
        listener(msg);
      }
    } catch { /* ignore parse errors */ }
  };

  ws.onclose = () => {
    for (const l of connectionListeners) l(false);
    reconnectTimer = setTimeout(connectWs, 2000);
  };

  ws.onerror = () => {
    ws?.close();
  };
}

// Tear down the shared socket when the last consumer unmounts. Cancels the
// pending reconnect and closes the socket without triggering another reconnect,
// and clears everConnected so a fresh mount starts from a clean slate.
function teardownWs() {
  if (reconnectTimer) {
    clearTimeout(reconnectTimer);
    reconnectTimer = null;
  }
  if (ws) {
    ws.onclose = null;
    ws.close();
    ws = null;
  }
  everConnected = false;
}

function addWsListener(fn: (msg: WsMessage) => void) {
  wsListeners.push(fn);
  return () => {
    wsListeners = wsListeners.filter((l) => l !== fn);
  };
}

function addConnectionListener(fn: (connected: boolean) => void) {
  connectionListeners.push(fn);
  return () => {
    connectionListeners = connectionListeners.filter((l) => l !== fn);
  };
}

function isWsConnected(): boolean {
  return ws?.readyState === WebSocket.OPEN;
}

// ── Hook ──

const MAX_LOG = 500;

const CAPACITY_FIELDS = [
  "enabled", "rx_buffer", "process_ms", "on_overflow", "source", "declared", "bytes_lost",
] as const;

const SINGLE_CLIENT_FIELDS = ["mode", "declared", "source", "open", "ignored", "refused"] as const;

export function useSimStore() {
  const [devices, setDevices] = useState<DeviceInfo[]>([]);
  const [log, setLog] = useState<LogEntry[]>([]);
  const [connected, setConnected] = useState(false);
  const [stopped, setStopped] = useState(false);
  const logRef = useRef(log);
  logRef.current = log;
  // The newest entry Clear removed, in the simulator's clock. Stored entries
  // at or before it stay cleared when the socket reopens.
  const clearedAtRef = useRef(0);

  // Called each time the socket opens. The socket is open first, so anything
  // logged from here on arrives live and the stored copy covers everything
  // before; an entry in both is shown once.
  const loadDevicesAndLog = useCallback(async () => {
    let current: DeviceInfo[];
    try {
      current = await fetchDevices();
    } catch {
      return;
    }
    setDevices(current);
    const results = await Promise.allSettled(
      current.map((d) => fetchLog(d.device_id, MAX_LOG)),
    );
    const stored = results.flatMap((r) => (r.status === "fulfilled" ? r.value : []));
    setLog((prev) => mergeStoredLog(prev, stored, clearedAtRef.current, MAX_LOG));
  }, []);

  // Connect WebSocket and poll devices on mount
  useEffect(() => {
    consumerCount++;
    connectWs();

    // Poll connection status
    const interval = setInterval(() => {
      setConnected(isWsConnected());
    }, 1000);

    // Initial device load
    fetchDevices()
      .then(setDevices)
      .catch(() => {});

    // Periodic refresh (in case we miss WS updates)
    const refresh = setInterval(() => {
      if (isWsConnected()) {
        fetchDevices()
          .then(setDevices)
          .catch(() => {});
      }
    }, 5000);

    return () => {
      clearInterval(interval);
      clearInterval(refresh);
      // The socket is a module-level singleton shared by all consumers; only
      // tear it down (and cancel the reconnect timer) once the last one leaves.
      consumerCount--;
      if (consumerCount === 0) {
        teardownWs();
      }
    };
  }, []);

  // Track connection state changes for stopped overlay
  useEffect(() => {
    const unsub = addConnectionListener((isConnected) => {
      setConnected(isConnected);
      if (!isConnected && everConnected) {
        // The WS dropped after we were connected. That alone doesn't mean the
        // simulator stopped — a transient blip drops the socket too. So ask the
        // API before showing the "stopped" overlay: a 200 means it was just a
        // blip and the socket will reconnect.
        //
        // What "gone" looks like changed when this UI moved behind the main
        // server. It used to mean the HTTP request itself failed, because the
        // simulator served this page and died with it. Now the main server
        // answers, and a dead simulator is a 503 from the proxy — which
        // `fetchDevices` turns into a rejection, so this still lands in the
        // catch. Keep those two facts together; they are one behaviour.
        fetchDevices()
          .then((d) => setDevices(d))
          .catch(() => setStopped(true));
      } else if (isConnected) {
        // Connected, or back: refresh everything, the log included.
        setStopped(false);
        void loadDevicesAndLog();
      }
    });
    return unsub;
  }, [loadDevicesAndLog]);

  // Listen to WebSocket messages
  useEffect(() => {
    const unsub = addWsListener((msg) => {
      if (msg.type === "state" && msg.device_id) {
        setDevices((prev) =>
          prev.map((d) => {
            if (d.device_id !== msg.device_id) return d;
            return {
              ...d,
              state: { ...d.state, [msg.key as string]: msg.value },
            };
          })
        );
      } else if (msg.type === "controls" && msg.device_id && Array.isArray(msg.controls)) {
        // The whole list, sent when a device's controls change while it runs
        // (a GPIO device's lines appear as its driver claims them).
        const controls = msg.controls as DeviceInfo["controls"];
        setDevices((prev) =>
          prev.map((d) => (d.device_id === msg.device_id ? { ...d, controls } : d))
        );
      } else if (msg.type === "error" && msg.device_id) {
        setDevices((prev) =>
          prev.map((d) => {
            if (d.device_id !== msg.device_id) return d;
            const errors = new Set(d.active_errors);
            if (msg.active) errors.add(msg.mode as string);
            else errors.delete(msg.mode as string);
            return { ...d, active_errors: Array.from(errors) };
          })
        );
      } else if (msg.type === "capacity" && msg.device_id) {
        // The simulator sends the whole capacity record (bytes lost included)
        // whenever it changes; the device's transport kind is not in it.
        const fields: Record<string, unknown> = {};
        for (const key of CAPACITY_FIELDS) {
          if (key in msg) fields[key] = msg[key];
        }
        setDevices((prev) =>
          prev.map((d) => {
            if (d.device_id !== msg.device_id || !d.capacity) return d;
            return { ...d, capacity: { ...d.capacity, ...(fields as Partial<CapacityInfo>) } };
          })
        );
      } else if (msg.type === "single_client" && msg.device_id) {
        // The whole record, sent whenever the mode or a connection changes.
        const fields: Record<string, unknown> = {};
        for (const key of SINGLE_CLIENT_FIELDS) {
          if (key in msg) fields[key] = msg[key];
        }
        setDevices((prev) =>
          prev.map((d) => {
            if (d.device_id !== msg.device_id || !d.single_client) return d;
            return { ...d, single_client: { ...d.single_client, ...(fields as Partial<SingleClientInfo>) } };
          })
        );
      } else if (msg.type === "protocol") {
        const entry: LogEntry = {
          timestamp: msg.timestamp as number,
          device_id: msg.device_id || "",
          direction: msg.direction as "in" | "out",
          data: msg.data as string,
          data_text: msg.data_text as string,
          client_id: msg.client_id as string || "",
        };
        setLog((prev) => {
          const next = [...prev, entry];
          return next.length > MAX_LOG ? next.slice(-MAX_LOG) : next;
        });
      }
    });

    return unsub;
  }, []);

  const clearLog = useCallback(() => {
    const shown = logRef.current;
    if (shown.length > 0) {
      clearedAtRef.current = Math.max(clearedAtRef.current, shown[shown.length - 1].timestamp);
    }
    setLog([]);
  }, []);

  return { devices, log, connected, stopped, clearLog };
}
