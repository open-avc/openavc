import { useState, useEffect, useCallback } from "react";
import { ShieldCheck } from "lucide-react";
import { ViewContainer } from "../components/layout/ViewContainer";
import { ConfirmDialog } from "../components/shared/ConfirmDialog";
import { BackupCards } from "./cloud/BackupCards";
import { cardStyle, helpTextStyle, labelStyle } from "./cloud/cardStyles";
import { CloudStatusCard } from "./cloud/CloudStatusCard";
import { useNavigationStore } from "../store/navigationStore";
import {
  getCloudStatus,
  cloudPair,
  cloudUnpair,
  type CloudPairResult,
  type CloudStatus,
} from "../api/restClient";
import { parseApiError } from "../api/errors";
import { cloudPaired, useCloudConnectionMark } from "../components/shared/cloudPairing";

const inputStyle: React.CSSProperties = {
  padding: "6px 10px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--bg-primary)",
  color: "var(--text-primary)",
  width: "100%",
  boxSizing: "border-box",
};

const btnStyle: React.CSSProperties = {
  padding: "6px 16px",
  fontSize: "var(--font-size-sm)",
  borderRadius: "var(--border-radius)",
  border: "1px solid var(--border-color)",
  background: "var(--accent-bg)",
  color: "#fff",
  cursor: "pointer",
  fontWeight: 500,
};

const btnDangerStyle: React.CSSProperties = {
  ...btnStyle,
  background: "#c0392b",
  borderColor: "#c0392b",
};

// Shown when the server unpaired but the cloud did not confirm removing the
// system: until somebody removes it there, the portal lists it as offline.
const UNPAIRED_HERE_ONLY =
  "Unpaired here, but the cloud did not confirm it, so the cloud portal may still list this system as offline. If it does, open the system in the portal and choose Unpair System.";

/** The pair form's cloud address: the server's default cloud until somebody
 *  edits it, then what they typed. */
function usePairAddress(status: CloudStatus | null): [string, (value: string) => void] {
  const [typed, setTyped] = useState<string | null>(null);
  return [typed ?? status?.default_cloud_api_url ?? "", setTyped];
}

/** The next step a pairing answer names while the trusted-certificate
 *  setting is off: get one, from Settings opened at that card. */
function TrustedCertificateNextStep() {
  return (
    <div
      style={{
        ...cardStyle,
        borderColor: "rgba(76, 175, 80, 0.45)",
        background: "rgba(76, 175, 80, 0.06)",
      }}
    >
      <div style={{ fontWeight: 600, marginBottom: "var(--space-xs)", display: "flex", alignItems: "center", gap: 6 }}>
        <ShieldCheck size={16} style={{ color: "rgb(76, 175, 80)" }} />
        Next step: get a trusted certificate
      </div>
      <p style={{ ...helpTextStyle, marginTop: 0 }}>
        Your cloud pairing can now issue this system a real, browser-trusted HTTPS
        certificate, with no more security warnings for anyone on this network, nothing to
        install on devices, and it renews automatically.
      </p>
      <button
        style={{ ...btnStyle, marginTop: "var(--space-sm)" }}
        onClick={() => useNavigationStore.getState().navigateTo(
          "settings", { type: "section", id: "trusted_certificate" },
        )}
      >
        Open Security settings
      </button>
    </div>
  );
}

export function CloudSettingsView() {
  const [status, setStatus] = useState<CloudStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [pairingToken, setPairingToken] = useState("");
  const [cloudApiUrl, setCloudApiUrl] = usePairAddress(status);
  const [pairing, setPairing] = useState(false);
  const [unpairing, setUnpairing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // The success line, and the next step the pairing answer named with it: the
  // two are shown and cleared together.
  const [success, setSuccess] = useState<{ text: string; nextStep?: CloudPairResult["next_step"] } | null>(null);
  const [showUnpairConfirm, setShowUnpairConfirm] = useState(false);

  const fetchStatus = useCallback(async () => {
    try {
      const s = await getCloudStatus();
      setStatus(s);
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setLoading(false);
    }
  }, []);

  const connectionMark = useCloudConnectionMark();
  useEffect(() => {
    fetchStatus();
    const interval = setInterval(fetchStatus, 10000);
    return () => clearInterval(interval);
  }, [fetchStatus, connectionMark]);

  const handlePair = useCallback(async () => {
    if (!pairingToken.trim()) return;
    setPairing(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await cloudPair(pairingToken.trim(), cloudApiUrl.trim());
      setPairingToken("");
      if (result.agent_started === false) {
        // Pairing persisted but the agent didn't connect — show the server's
        // warning instead of an unqualified success.
        setError(result.warning ?? "Paired, but the cloud connection did not start. Check the server logs.");
      } else {
        setSuccess({
          text: `Paired with ${result.cloud}. System ID: ${result.system_id}`,
          nextStep: result.next_step,
        });
      }
      await fetchStatus();
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setPairing(false);
    }
  }, [pairingToken, cloudApiUrl, fetchStatus]);

  const handleUnpair = useCallback(async () => {
    setShowUnpairConfirm(false);
    setUnpairing(true);
    setError(null);
    setSuccess(null);
    try {
      const result = await cloudUnpair();
      if (result.portal_removed === false) {
        setError(UNPAIRED_HERE_ONLY);
      } else {
        setSuccess({ text: "Unpaired, and removed from the cloud portal." });
      }
      await fetchStatus();
    } catch (e) {
      setError(parseApiError(e));
    } finally {
      setUnpairing(false);
    }
  }, [fetchStatus]);

  if (loading) {
    return (
      <ViewContainer title="Cloud Connection">
        <div style={{ color: "var(--text-muted)", padding: "var(--space-lg)" }}>
          Loading...
        </div>
      </ViewContainer>
    );
  }

  const isPaired = cloudPaired(status);

  return (
    <ViewContainer title="Cloud Connection">
      <div style={{ maxWidth: 600 }}>
        <CloudStatusCard status={status} />

        {/* Messages */}
        {error && (
          <div
            style={{
              ...cardStyle,
              borderColor: "#c0392b",
              color: "#e74c3c",
              background: "rgba(192, 57, 43, 0.1)",
            }}
          >
            {error}
          </div>
        )}
        {success && (
          <div
            style={{
              ...cardStyle,
              borderColor: "#27ae60",
              color: "#2ecc71",
              background: "rgba(39, 174, 96, 0.1)",
            }}
          >
            {success.text}
          </div>
        )}
        {/* The next step the pairing answer named. */}
        {success?.nextStep === "trusted_certificate" && <TrustedCertificateNextStep />}

        <BackupCards paired={isPaired} />
        {!isPaired ? (
          <div style={cardStyle}>
            <h3
              style={{
                fontSize: "var(--font-size-base)",
                fontWeight: 600,
                marginBottom: "var(--space-md)",
              }}
            >
              Pair with OpenAVC Cloud
            </h3>
            <p style={helpTextStyle}>
              Enter the pairing token from your{" "}
              <a
                href="https://cloud.openavc.com"
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "var(--accent)" }}
              >
                OpenAVC Cloud
              </a>{" "}
              account. You can generate one at Systems &gt; Add System.
              Don't have an account?{" "}
              <a
                href="https://cloud.openavc.com"
                target="_blank"
                rel="noopener noreferrer"
                style={{ color: "var(--accent)" }}
              >
                Sign up free
              </a>.
            </p>

            <div style={{ marginTop: "var(--space-md)" }}>
              <div style={labelStyle}>Pairing Token</div>
              <input
                style={inputStyle}
                type="text"
                placeholder="Paste your pairing token here"
                value={pairingToken}
                onChange={(e) => setPairingToken(e.target.value)}
                disabled={pairing}
              />
            </div>

            <div style={{ marginTop: "var(--space-md)" }}>
              <div style={labelStyle}>Cloud API URL</div>
              <input
                style={inputStyle}
                type="text"
                value={cloudApiUrl}
                onChange={(e) => setCloudApiUrl(e.target.value)}
                disabled={pairing}
              />
              <p style={helpTextStyle}>
                Default is fine for most users. Only change this if you're
                running a self-hosted cloud instance.
              </p>
            </div>

            <div style={{ marginTop: "var(--space-lg)" }}>
              <button
                style={{
                  ...btnStyle,
                  opacity: pairing || !pairingToken.trim() ? 0.5 : 1,
                }}
                onClick={handlePair}
                disabled={pairing || !pairingToken.trim()}
              >
                {pairing ? "Pairing..." : "Pair"}
              </button>
            </div>
          </div>
        ) : (
          <div style={cardStyle}>
            <h3
              style={{
                fontSize: "var(--font-size-base)",
                fontWeight: 600,
                marginBottom: "var(--space-md)",
              }}
            >
              Manage Connection
            </h3>
            <p style={helpTextStyle}>
              This system is paired with OpenAVC Cloud. Unpairing will
              disconnect from the cloud platform and remove the stored
              credentials.
            </p>
            <div style={{ marginTop: "var(--space-lg)" }}>
              <button
                style={{ ...btnDangerStyle, opacity: unpairing ? 0.5 : 1 }}
                onClick={() => setShowUnpairConfirm(true)}
                disabled={unpairing}
              >
                {unpairing ? "Unpairing..." : "Unpair"}
              </button>
            </div>
          </div>
        )}
      </div>
      {showUnpairConfirm && (
        <ConfirmDialog
          title="Unpair from Cloud"
          message="Unpair from cloud? This also removes the system from the cloud portal. You will need a new pairing token to reconnect."
          confirmLabel="Unpair"
          onConfirm={handleUnpair}
          onCancel={() => setShowUnpairConfirm(false)}
        />
      )}
    </ViewContainer>
  );
}
