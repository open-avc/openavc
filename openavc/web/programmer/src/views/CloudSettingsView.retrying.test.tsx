import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen } from "@testing-library/react";

vi.mock("../api/restClient", () => ({
  getCloudStatus: vi.fn(),
  cloudPair: vi.fn(),
  cloudUnpair: vi.fn(),
}));

import * as api from "../api/restClient";
import type { CloudStatus } from "../api/systemClient";
import { useConnectionStore } from "../store/connectionStore";
import { CloudSettingsView } from "./CloudSettingsView";

const TRYING = "This system is trying to reach the cloud and reconnects on its own once the cloud answers.";

const CONNECTING: CloudStatus = {
  enabled: true,
  connected: false,
  state: "connecting",
  state_label: "Disconnected",
  state_sentence: TRYING,
  system_id: "sys-1",
  endpoint: "wss://cloud.example.net/agent/v1",
  unpaired_reason: "",
  default_cloud_api_url: "https://cloud.example.net",
};

function withCloudService(state: string, reason: string) {
  useConnectionStore.setState({
    liveState: {
      ...useConnectionStore.getState().liveState,
      "system.service.cloud_agent.state": state,
      "system.service.cloud_agent.reason": reason,
    },
  });
}

describe("CloudSettingsView while the system cannot reach the cloud", () => {
  const before = useConnectionStore.getState().liveState;

  beforeEach(() => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(CONNECTING);
  });

  afterEach(() => {
    useConnectionStore.setState({ liveState: before });
  });

  it("says why the last try failed, above what happens next", async () => {
    withCloudService("retrying", "Cannot reach OpenAVC Cloud.");
    render(<CloudSettingsView />);
    expect(await screen.findByText(TRYING)).toBeTruthy();
    expect(screen.getByText("Cannot reach OpenAVC Cloud.")).toBeTruthy();
  });

  it("says no reason while the connection is not retrying", async () => {
    withCloudService("running", "Cannot reach OpenAVC Cloud.");
    render(<CloudSettingsView />);
    expect(await screen.findByText(TRYING)).toBeTruthy();
    expect(screen.queryByText("Cannot reach OpenAVC Cloud.")).toBeNull();
  });
});
