import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// An mDNS fingerprint can be scoped to the instance names its driver
// controls, for a maker that announces one service type for a whole line.

import { DiscoveryHintsEditor } from "./DiscoveryHintsEditor";
import type { DriverDefinition } from "../../api/types";

function draft(discovery: unknown): DriverDefinition {
  return {
    id: "acme_hub",
    name: "Acme Hub",
    transport: "tcp",
    discovery,
  } as unknown as DriverDefinition;
}

const LABEL = "Instance name pattern";

describe("The instance name pattern on an mDNS fingerprint", () => {
  it("writes the pattern into the entry and drops it when cleared", () => {
    const onUpdate = vi.fn();
    const { rerender } = render(
      <DiscoveryHintsEditor draft={draft({ mdns: "_acme-ctl._tcp.local." })} onUpdate={onUpdate} />,
    );
    fireEvent.change(screen.getByLabelText(LABEL), { target: { value: "^AcmeHub" } });
    const scoped = onUpdate.mock.calls.at(-1)?.[0].discovery;
    expect(scoped).toEqual({
      mdns: [{ service: "_acme-ctl._tcp.local.", instance_pattern: "^AcmeHub" }],
    });

    rerender(<DiscoveryHintsEditor draft={draft(scoped)} onUpdate={onUpdate} />);
    expect((screen.getByLabelText(LABEL) as HTMLInputElement).value).toBe("^AcmeHub");
    fireEvent.change(screen.getByLabelText(LABEL), { target: { value: "" } });
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery).toEqual({
      mdns: ["_acme-ctl._tcp.local."],
    });
  });

  it("keeps the pattern beside a TXT filter and the cross-vendor flag", () => {
    const onUpdate = vi.fn();
    render(
      <DiscoveryHintsEditor
        draft={draft({
          mdns: { service: "_acme-ctl._tcp.local.", txt: { tier: "pro" }, cross_vendor: true },
        })}
        onUpdate={onUpdate}
      />,
    );
    fireEvent.change(screen.getByLabelText(LABEL), { target: { value: "^AcmeHub" } });
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery).toEqual({
      mdns: [{
        service: "_acme-ctl._tcp.local.",
        txt: { tier: "pro" },
        instance_pattern: "^AcmeHub",
        cross_vendor: true,
      }],
    });
  });
});
