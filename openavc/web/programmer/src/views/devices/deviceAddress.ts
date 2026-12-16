import type { DeviceAddress, DeviceConnectionTest } from "../../api/types";
import { transportTraits } from "../../components/shared/transportTraits";

// A device's address as a person reads it: "10.0.0.5:4000", "COM3",
// "/dev/gpiochip0" for a GPIO device, or "10.0.0.7:4999 through Rack iTach"
// for a device reached through a bridge. A device with no network address
// has its local path where a port would be (the server's
// core/device_config.connection_of). Empty when the device has no address
// yet.
export function formatDeviceAddress(
  address: DeviceAddress | undefined,
  bridgeName: (bridgeId: string) => string = (id) => id,
): string {
  if (!address) return "";
  const { transport, host, port, bridge } = address;
  let text: string;
  if (transportTraits(transport)?.addressed === false) {
    text = port == null ? "" : String(port);
  } else if (host) {
    text = port == null ? host : `${host}:${port}`;
  } else {
    text = "";
  }
  if (text && bridge) text += ` through ${bridgeName(bridge)}`;
  return text;
}

// The line Test Connection shows. A failure is the server's sentence as it
// is: it names the address when the address is what failed. A device that is
// connected already is answered from that connection, with no time to show
// (the note under the line says so).
export function connectionTestText(
  result: DeviceConnectionTest,
  bridgeName: (bridgeId: string) => string = (id) => id,
): string {
  if (!result.success) return result.error || "The connection test failed.";
  const address = formatDeviceAddress(result.connection, bridgeName);
  const time = result.latency_ms == null ? "" : ` (${result.latency_ms} ms)`;
  return address ? `Connected to ${address}${time}` : `Connected${time}`;
}
