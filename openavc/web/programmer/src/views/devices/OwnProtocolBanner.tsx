/**
 * Commands, replies, state values or IR codes a device's config holds that
 * its driver does not take (`DeviceInfo.own_protocol_notes`, the server's
 * sentences): what they replace of the driver's and what they add. They run
 * over the driver's as they always have, and only a driver that takes them
 * gets an editor on this page (DeviceConfigEditors), so this note is the one
 * place the page shows them.
 */
import { DeviceNoteBanner } from "./DeviceNoteBanner";

export function OwnProtocolBanner({ notes }: { notes: string[] | undefined }) {
  return <DeviceNoteBanner testId="own-protocol-banner" lines={notes} />;
}
