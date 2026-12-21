import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";

// The Rollback card says what does not work on the previous version: a
// project saved here opens there with every field kept, but sub-pages, Web
// Page elements and condition values that start with $ arrived in 0.42.0.

const liveState: Record<string, unknown> = {};

vi.mock("../store/connectionStore", () => ({
  useConnectionStore: (selector: (s: { liveState: Record<string, unknown> }) => unknown) =>
    selector({ liveState }),
}));

const status = { rollback_version: "" };

vi.mock("../api/restClient", () => ({
  getUpdateStatus: vi.fn(async () => ({
    current_version: "0.42.1",
    deployment_type: "macos_app",
    can_self_update: true,
    rollback_available: true,
    rollback_version: status.rollback_version,
  })),
  getUpdateHistory: vi.fn(async () => []),
  checkForUpdates: vi.fn(async () => ({ update_available: false })),
  applyUpdate: vi.fn(async () => ({ success: true })),
  rollbackUpdate: vi.fn(async () => ({ success: true })),
}));

import { UpdatesView } from "./UpdatesView";

const LINE = /has no sub-pages, Web Page elements or condition values that start with/;

beforeEach(() => {
  for (const k of Object.keys(liveState)) delete liveState[k];
  liveState["system.update_status"] = "idle";
  liveState["system.version"] = "0.42.1";
});

describe("the Rollback card", () => {
  it("says what does not work on a previous version older than 0.42.0", async () => {
    status.rollback_version = "0.41.0";
    render(<UpdatesView />);
    expect(
      await screen.findByText(
        "v0.41.0 has no sub-pages, Web Page elements or condition values that start with $. " +
          "They stay in your projects but do not work until you update again.",
      ),
    ).toBeInTheDocument();
  });

  it.each(["0.42.0", "0.42.1-rc1", "unknown-build"])("says nothing of them for a previous version of %s", async (version) => {
    status.rollback_version = version;
    render(<UpdatesView />);
    expect(await screen.findByText(`Previous version: v${version}`)).toBeInTheDocument();
    expect(screen.queryByText(LINE)).toBeNull();
  });
});
