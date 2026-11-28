import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";

// A blank Response Delay is the simulator's own default, the one every
// simulated device waits when its simulator does not say: the field shows the
// value the server generates, never a number of its own.

import { SimulatorEditor } from "./SimulatorEditor";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

// A default no hand-typed number in the editor could match.
const DEFAULT_REPLY_DELAY = 0.37;

vi.mock("../../api/types.gen", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../../api/types.gen")>()),
  DEFAULT_REPLY_DELAY: 0.37,
}));

function draft(): DriverDraft {
  return {
    id: "acme_widget",
    name: "Acme Widget",
    manufacturer: "Acme",
    category: "display",
    version: "1.0.0",
    transport: "tcp",
    default_config: { host: "", port: 5000, inter_command_delay: 0.2 },
    config_schema: {},
    state_variables: {},
    commands: {},
    responses: [],
  } as unknown as DriverDraft;
}

describe("the Simulation tab's Response Delay", () => {
  it("names the simulator's default for a blank delay", () => {
    render(<SimulatorEditor draft={draft()} onUpdate={vi.fn()} />);
    expect(screen.getByPlaceholderText(String(DEFAULT_REPLY_DELAY))).toBeTruthy();
    expect(
      screen.getByText(/blank for the default \(0\.37\)/),
    ).toBeTruthy();
  });
});
