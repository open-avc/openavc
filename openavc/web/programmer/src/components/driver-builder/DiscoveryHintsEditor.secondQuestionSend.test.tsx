import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A probe's second question may send text (send_ascii) or bytes (send_hex).
// Editing what it sends keeps the form it was written in: text typed into a
// text question is not written as hex, which the discovery reader refuses.

import { DiscoveryHintsEditor } from "./DiscoveryHintsEditor";
import type { DriverDefinition } from "../../api/types";

function renderStep(then: Record<string, unknown>) {
  const onUpdate = vi.fn();
  render(
    <DiscoveryHintsEditor
      draft={
        {
          id: "acme_widget",
          name: "Acme Widget",
          transport: "tcp",
          discovery: {
            tcp_probe: { port: 5000, send_ascii: "ID?", expect: "ACME", then },
          },
        } as unknown as DriverDefinition
      }
      onUpdate={onUpdate}
    />,
  );
  return onUpdate;
}

const writtenStep = (onUpdate: ReturnType<typeof vi.fn>) =>
  onUpdate.mock.calls.at(-1)?.[0].discovery.tcp_probe.then;

describe("Editing what a second question sends", () => {
  it("keeps a text question text", () => {
    const onUpdate = renderStep({ send_ascii: "BIG?", expect_silence: true });
    fireEvent.change(screen.getByDisplayValue("BIG?"), {
      target: { value: "BIGGER?" },
    });
    expect(writtenStep(onUpdate)).toEqual({
      send_ascii: "BIGGER?",
      expect_silence: true,
    });
  });

  it("keeps a bytes question bytes", () => {
    const onUpdate = renderStep({ send_hex: "B0 63", expect_silence: true });
    fireEvent.change(screen.getByDisplayValue("B0 63"), {
      target: { value: "B0 63 00" },
    });
    expect(writtenStep(onUpdate)).toEqual({
      send_hex: "B0 63 00",
      expect_silence: true,
    });
  });
});
