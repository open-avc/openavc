import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";

import type * as audit from "../../../../api/auditClient";
import { ContractSummary } from "./ContractSummary";

// A channel or zone the device named that is not set up on this device is the
// device answering for more than was configured, not something the driver got
// wrong: the listen step lists it apart.

function listen(contract: audit.AuditListen["contract"]): audit.AuditListen {
  return { contract } as audit.AuditListen;
}

const LABELS = {
  unmatched_response: "A reply matched none of the driver's rules",
  child_unregistered: "Status for a channel or zone that is not set up on this device",
};

describe("ContractSummary", () => {
  it("lists a channel beyond the setup apart from what the driver could not handle", () => {
    render(
      <ContractSummary
        listen={listen({
          counts: { unmatched_response: 2, child_unregistered: 9 },
          labels: LABELS,
          beyond_setup: ["child_unregistered"],
          recent: [],
        })}
      />,
    );
    const driver = screen.getByText("What the driver could not handle").parentElement!;
    const device = screen.getByText("What the device reported beyond this setup").parentElement!;
    expect(driver.textContent).toContain("A reply matched none of the driver's rules: 2");
    expect(driver.textContent).not.toContain("not set up on this device");
    expect(device.textContent).toContain("Status for a channel or zone that is not set up on this device: 9");
    expect(device.textContent).toContain("Not counted against the driver.");
  });

  it("says nothing of the driver when the device's extra channels are all there is", () => {
    render(
      <ContractSummary
        listen={listen({
          counts: { child_unregistered: 4 },
          labels: LABELS,
          beyond_setup: ["child_unregistered"],
          recent: [],
        })}
      />,
    );
    expect(screen.queryByText("What the driver could not handle")).toBeNull();
    expect(screen.getByText("What the device reported beyond this setup")).toBeTruthy();
  });
});
