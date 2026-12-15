import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A TCP probe can refuse every Telnet option a device offers, for a device
// that waits for its options to be answered before it says anything else.

import { DiscoveryHintsEditor } from "./DiscoveryHintsEditor";
import type { DriverDefinition } from "../../api/types";

function draft(discovery: unknown): DriverDefinition {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    transport: "tcp",
    discovery,
  } as unknown as DriverDefinition;
}

const LABEL = "refuse every Telnet option the device offers";

describe("The Telnet setting on a TCP probe", () => {
  it("writes telnet: true when turned on and drops it when turned off", () => {
    const onUpdate = vi.fn();
    const { rerender } = render(
      <DiscoveryHintsEditor
        draft={draft({ tcp_probe: { port: 23, expect: "Welcome" } })}
        onUpdate={onUpdate}
      />,
    );
    fireEvent.click(screen.getByLabelText(LABEL));
    const on = onUpdate.mock.calls.at(-1)?.[0].discovery;
    expect(on).toEqual({ tcp_probe: { port: 23, expect: "Welcome", telnet: true } });

    rerender(<DiscoveryHintsEditor draft={draft(on)} onUpdate={onUpdate} />);
    expect((screen.getByLabelText(LABEL) as HTMLInputElement).checked).toBe(true);
    fireEvent.click(screen.getByLabelText(LABEL));
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery).toEqual({
      tcp_probe: { port: 23, expect: "Welcome" },
    });
  });

  it("is not offered on a UDP probe", () => {
    render(
      <DiscoveryHintsEditor
        draft={draft({ udp_probe: { port: 9000, send_ascii: "ID?", expect: "ACME" } })}
        onUpdate={vi.fn()}
      />,
    );
    expect(screen.queryByLabelText(LABEL)).toBeNull();
  });
});
