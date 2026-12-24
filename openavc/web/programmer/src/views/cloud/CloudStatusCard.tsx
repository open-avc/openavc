/** The Cloud Connection page's status card: the server's word for the pairing,
 *  what is happening or what to do, and the connection's own details. */
import type { CSSProperties } from "react";
import { Loader2 } from "lucide-react";
import { CloudUpgradeNotice } from "../../components/shared/CloudUpgradeNotice";
import { CopyButton } from "../../components/shared/CopyButton";
import {
  cloudLabel, cloudPaired, cloudRetryReason, cloudSentence, cloudStopSentence, cloudTone, type CloudTone,
} from "../../components/shared/cloudPairing";
import type { CloudStatus } from "../../api/restClient";
import { useConnectionStore } from "../../store/connectionStore";
import { cardStyle, helpTextStyle, labelStyle, valueStyle } from "./cardStyles";

function formatUptime(s: number): string {
  if (s < 60) return `${Math.floor(s)}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  const h = Math.floor(s / 3600);
  const mn = Math.floor((s % 3600) / 60);
  return `${h}h ${mn}m`;
}

/** Green connected, red broken, grey never asked for. A first try still under
 *  way is none of the three: ToneMark draws it as something in progress.
 *
 *  The third one used to wear the second one's colour: a system nobody had
 *  ever paired opened this page to a red dot reading "Not Configured", which
 *  is the look of something that has gone wrong rather than something not yet
 *  chosen. The dashboard tile says "Not set up" in grey; this is the same
 *  state and says the same thing. */
const statusDotStyle = (state: CloudTone): CSSProperties => ({
  display: "inline-block",
  width: 10,
  height: 10,
  borderRadius: "50%",
  background: state === "connected" ? "#2ecc71" : state === "faulted" ? "#e74c3c" : "var(--text-muted)",
  marginRight: "var(--space-sm)",
});

/** The mark beside the status word. */
function ToneMark({ tone }: { tone: CloudTone }) {
  if (tone !== "connecting") return <span style={statusDotStyle(tone)} />;
  return (
    <Loader2
      size={14}
      style={{ animation: "spin 1s linear infinite", color: "var(--text-secondary)", marginRight: "var(--space-sm)" }}
    />
  );
}

/** While the system is connecting: that it is, and how long that takes. Once a
 *  try has failed: why, from the cloud connection's service record (the
 *  Dashboard's Services line), then what happens next. Nothing otherwise. */
function ConnectingLines({ status }: { status: CloudStatus | null }) {
  const serviceState = useConnectionStore((s) => s.liveState["system.service.cloud_agent.state"]);
  const serviceReason = useConnectionStore((s) => s.liveState["system.service.cloud_agent.reason"]);
  if (status?.state !== "connecting" && status?.state !== "retrying") return null;
  const reason = status.state === "retrying" ? cloudRetryReason(serviceState, serviceReason) : "";
  const sentence = cloudSentence(status);
  return (
    <>
      {!!reason && (
        <p style={{ ...helpTextStyle, marginTop: 0, marginBottom: "var(--space-xs)", color: "var(--color-warning, #f59e0b)" }}>
          {reason}
        </p>
      )}
      {!!sentence && (
        <p style={{ ...helpTextStyle, marginTop: 0, marginBottom: "var(--space-md)" }}>{sentence}</p>
      )}
    </>
  );
}

/** Nothing is trying any more: what happened and what fixes it. */
function StopNotice({ sentence }: { sentence: string }) {
  if (!sentence) return null;
  return (
    <div
      style={{
        marginTop: "var(--space-sm)",
        padding: "var(--space-sm)",
        borderRadius: "var(--radius-sm)",
        background: "rgba(231,76,60,0.08)",
        border: "1px solid rgba(231,76,60,0.25)",
        fontSize: "var(--font-size-sm)",
        color: "var(--text-secondary)",
      }}
    >
      {sentence}
    </div>
  );
}

/** One of the connection's identifiers, with a button that copies it. */
function CopiedValue({ label, value }: { label: string; value: string }) {
  return (
    <>
      <div style={labelStyle}>{label}</div>
      <div style={{ ...valueStyle, display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
        <code style={{ fontSize: "var(--font-size-sm)" }}>{value}</code>
        {!!value && <CopyButton value={value} />}
      </div>
    </>
  );
}

function PlainValue({ label, value }: { label: string; value: string }) {
  return (
    <>
      <div style={labelStyle}>{label}</div>
      <div style={valueStyle}>{value}</div>
    </>
  );
}

/** Which system this is to the cloud, and how the running connection is. */
function ConnectionDetails({ status }: { status: CloudStatus }) {
  return (
    <>
      <CopiedValue label="System ID" value={status.system_id} />
      <CopiedValue label="Cloud Endpoint" value={status.endpoint} />
      {status.connected && status.uptime != null && (
        <PlainValue label="Connection Uptime" value={formatUptime(status.uptime)} />
      )}
      {!!status.session_id && <CopiedValue label="Session ID" value={status.session_id} />}
      {!!status.last_heartbeat && (
        <PlainValue label="Last Heartbeat" value={new Date(status.last_heartbeat).toLocaleTimeString()} />
      )}
    </>
  );
}

export function CloudStatusCard({ status }: { status: CloudStatus | null }) {
  return (
    <div style={cardStyle}>
      <div style={labelStyle}>Status</div>
      <div style={{ ...valueStyle, display: "flex", alignItems: "center" }}>
        <ToneMark tone={cloudTone(status)} />
        {cloudLabel(status)}
      </div>
      <StopNotice sentence={cloudStopSentence(status)} />
      <ConnectingLines status={status} />
      {status && cloudPaired(status) && (
        <>
          <CloudUpgradeNotice style={{ margin: "var(--space-sm) 0 var(--space-md)" }} />
          <ConnectionDetails status={status} />
        </>
      )}
    </div>
  );
}
