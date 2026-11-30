import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A probe's second question with no wait written waits as long as its probe
// does (the probe's own wait, else the contract's default for a TCP probe).
// The Discovery tab shows that wait, and writes none until the author does.

import { DiscoveryHintsEditor } from "./DiscoveryHintsEditor";
import { TCP_PROBE_TIMEOUT_MS, type DriverDefinition } from "../../api/types";

const STEP = { send_hex: "B0 63", expect_silence: true };

function renderProbe(probe: Record<string, unknown>) {
  const onUpdate = vi.fn();
  render(
    <DiscoveryHintsEditor
      draft={
        {
          id: "acme_widget",
          name: "Acme Widget",
          transport: "tcp",
          discovery: { tcp_probe: probe },
        } as unknown as DriverDefinition
      }
      onUpdate={onUpdate}
    />,
  );
  return onUpdate;
}

const waitBox = () =>
  screen.getByLabelText("Second question timeout (ms)") as HTMLInputElement;

describe("A second question with no wait written", () => {
  it("shows its probe's wait", () => {
    renderProbe({ port: 5000, timeout_ms: 1500, then: STEP });
    expect(waitBox().value).toBe("");
    expect(waitBox().placeholder).toBe("1500");
  });

  it("shows the contract's wait when its probe writes none either", () => {
    renderProbe({ port: 5000, then: STEP });
    expect(waitBox().placeholder).toBe(String(TCP_PROBE_TIMEOUT_MS));
  });

  it("writes no wait when the box is cleared", () => {
    const onUpdate = renderProbe({
      port: 5000,
      then: { ...STEP, timeout_ms: 800 },
    });
    fireEvent.change(waitBox(), { target: { value: "" } });
    expect(onUpdate.mock.calls.at(-1)?.[0].discovery.tcp_probe.then).toEqual(
      STEP,
    );
  });
});
