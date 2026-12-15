import { TLS_ONLY_PROBE_KEYS, type DriverDiscoveryProbe } from "../../api/types";
import { CHECK, FIELD_W, HELP, MONO, ROW } from "./discoveryEditorStyles";

/** How a TCP probe's connection is opened: wrapped in TLS (with the device's
 *  certificate subject to match), and whether it answers a Telnet server's
 *  option negotiation. */
export function ProbeConnectionOptions({
  probe,
  onChange,
}: {
  probe: DriverDiscoveryProbe;
  onChange: (probe: DriverDiscoveryProbe) => void;
}) {
  // A key only TLS reads (the contract's TLS_ONLY_PROBE_KEYS, cert_subject)
  // is refused on a probe without tls: true, so turning TLS off drops each.
  const setTls = (next: boolean) => {
    if (next) {
      onChange({ ...probe, tls: true });
      return;
    }
    const rest: DriverDiscoveryProbe = { ...probe };
    delete rest.tls;
    for (const key of TLS_ONLY_PROBE_KEYS) delete rest[key];
    onChange(rest);
  };

  const setTelnet = (next: boolean) => {
    const rest: DriverDiscoveryProbe = { ...probe };
    delete rest.telnet;
    onChange(next ? { ...rest, telnet: true } : rest);
  };

  return (
    <>
      <div style={ROW}>
        <span style={FIELD_W}>TLS</span>
        <label style={CHECK}>
          <input
            type="checkbox"
            checked={!!probe.tls}
            onChange={(e) => setTls(e.target.checked)}
          />
          wrap the connection in TLS
        </label>
      </div>
      {probe.tls && (
        <div style={ROW}>
          <span style={FIELD_W}>Cert subject</span>
          <input
            type="text"
            placeholder="CN=ACME-"
            value={probe.cert_subject ?? ""}
            onChange={(e) =>
              onChange({
                ...probe,
                cert_subject: e.target.value || undefined,
              })
            }
            style={MONO}
          />
        </div>
      )}
      <div style={{ ...HELP, marginTop: 0 }}>
        Turn TLS on for a device that only answers over HTTPS. With it on you
        can also match the name on the device's own certificate, a regex against
        the certificate subject, which identifies gear that says nothing useful
        on the wire. A probe with only a certificate subject and no send/expect
        matches on the certificate alone.
      </div>

      <div style={ROW}>
        <span style={FIELD_W}>Telnet</span>
        <label style={CHECK}>
          <input
            type="checkbox"
            checked={!!probe.telnet}
            onChange={(e) => setTelnet(e.target.checked)}
          />
          refuse every Telnet option the device offers
        </label>
      </div>
      <div style={{ ...HELP, marginTop: 0 }}>
        Turn this on for a Telnet device that waits for its options to be
        answered before it sends anything else. The probe declines each one,
        then matches what the device says next, ignoring the option bytes. To
        ask the device something after its welcome line, use a second question.
      </div>
    </>
  );
}
