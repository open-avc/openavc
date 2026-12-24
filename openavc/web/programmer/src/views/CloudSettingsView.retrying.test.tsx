import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { act, render, screen } from "@testing-library/react";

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

const RETRYING: CloudStatus = {
  enabled: true,
  connected: false,
  state: "retrying",
  state_label: "Disconnected",
  state_sentence: TRYING,
  system_id: "sys-1",
  endpoint: "wss://cloud.example.net/agent/v1",
  unpaired_reason: "",
  default_cloud_api_url: "https://cloud.example.net",
};

const FIRST_TRY = "Connecting to OpenAVC Cloud. This usually takes a few seconds.";
const CONNECTING: CloudStatus = {
  ...RETRYING, state: "connecting", state_label: "Connecting…", state_sentence: FIRST_TRY,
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
    vi.mocked(api.getCloudStatus).mockResolvedValue(RETRYING);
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

  it("says Connecting… once, with no reason, while the first try is under way", async () => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(CONNECTING);
    withCloudService("retrying", FIRST_TRY);
    render(<CloudSettingsView />);
    expect(await screen.findByText("Connecting…")).toBeTruthy();
    expect(screen.getAllByText(FIRST_TRY)).toHaveLength(1);
    expect(screen.queryByText("Disconnected")).toBeNull();
  });

  it("says Connected as soon as the connection comes up, not at the page's next check", async () => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(CONNECTING);
    withCloudService("retrying", FIRST_TRY);
    render(<CloudSettingsView />);
    await screen.findByText("Connecting…");

    vi.mocked(api.getCloudStatus).mockResolvedValue({
      ...CONNECTING, connected: true, state: "connected", state_label: "Connected", state_sentence: "",
    });
    act(() => withCloudService("running", ""));
    expect(await screen.findByText("Connected")).toBeTruthy();
    expect(screen.queryByText("Connecting…")).toBeNull();
  });

  it("says Disconnected and why as soon as the first try fails", async () => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(CONNECTING);
    withCloudService("retrying", FIRST_TRY);
    render(<CloudSettingsView />);
    await screen.findByText("Connecting…");

    vi.mocked(api.getCloudStatus).mockResolvedValue(RETRYING);
    act(() => withCloudService("retrying", "Cannot reach OpenAVC Cloud."));
    expect(await screen.findByText("Disconnected")).toBeTruthy();
    expect(screen.getByText("Cannot reach OpenAVC Cloud.")).toBeTruthy();
  });
});
