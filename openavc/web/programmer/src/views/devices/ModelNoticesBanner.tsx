/**
 * What a product's description of itself holds that OpenAVC reads past or
 * works around (`DeviceInfo.model_notices`, one server sentence a kind). The
 * device runs; the description is the manufacturer's to correct, in the
 * product's firmware, so this is a note rather than a warning.
 */
import { DeviceNoteBanner } from "./DeviceNoteBanner";

export function ModelNoticesBanner({ notices }: { notices: string[] | undefined }) {
  return (
    <DeviceNoteBanner
      testId="model-notices-banner"
      lines={notices}
      footer="Its manufacturer can correct this in the product's firmware."
    />
  );
}
