import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

vi.mock("../api/restClient", () => ({
  getCloudStatus: vi.fn(),
  cloudPair: vi.fn(),
  cloudUnpair: vi.fn(),
}));

import * as api from "../api/restClient";
import type { CloudPairResult, CloudStatus } from "../api/systemClient";
import { useNavigationStore } from "../store/navigationStore";
import { CloudSettingsView } from "./CloudSettingsView";

const NOT_PAIRED: CloudStatus = {
  enabled: false,
  connected: false,
  state: "not_paired",
  state_label: "Not set up",
  state_sentence: "",
  system_id: "",
  endpoint: "",
  default_cloud_api_url: "https://cloud.example.net",
};

const PAIRED: CloudStatus = {
  ...NOT_PAIRED,
  enabled: true,
  state: "connecting",
  state_label: "Connecting",
  system_id: "sys-1",
  endpoint: "wss://cloud.example.net/agent/v1",
};

const STARTED: CloudPairResult = {
  status: "paired", system_id: "sys-1", endpoint: "wss://cloud.example.net/agent/v1",
  cloud: "cloud.example.net", agent_started: true, next_step: "trusted_certificate",
};

const NEXT_STEP = "Next step: get a trusted certificate";

async function pair() {
  render(<CloudSettingsView />);
  await userEvent.type(await screen.findByPlaceholderText("Paste your pairing token here"), "tok");
  vi.mocked(api.getCloudStatus).mockResolvedValue(PAIRED);
  await userEvent.click(screen.getByRole("button", { name: /pair/i }));
  await screen.findByText("Paired with cloud.example.net. System ID: sys-1");
}

describe("CloudSettingsView next step after pairing", () => {
  beforeEach(() => {
    vi.mocked(api.getCloudStatus).mockResolvedValue(NOT_PAIRED);
  });

  it("points at the trusted certificate when the pairing answer names it", async () => {
    vi.mocked(api.cloudPair).mockResolvedValue(STARTED);
    await pair();
    expect(screen.getByText(NEXT_STEP)).toBeInTheDocument();
  });

  it("opens Settings at the trusted certificate", async () => {
    vi.mocked(api.cloudPair).mockResolvedValue(STARTED);
    await pair();
    await userEvent.click(screen.getByRole("button", { name: "Open Security settings" }));
    const nav = useNavigationStore.getState();
    expect(nav.activeView).toBe("settings");
    expect(nav.pendingFocus).toEqual({ type: "section", id: "trusted_certificate" });
  });

  it("says nothing more when the answer names no next step", async () => {
    vi.mocked(api.cloudPair).mockResolvedValue({ ...STARTED, next_step: null });
    await pair();
    expect(screen.queryByText(NEXT_STEP)).not.toBeInTheDocument();
  });

  it("says nothing more when the connection did not start", async () => {
    vi.mocked(api.cloudPair).mockResolvedValue({
      ...STARTED, agent_started: false, next_step: null,
      warning: "Pairing saved, but the cloud connection did not start.",
    });
    render(<CloudSettingsView />);
    await userEvent.type(await screen.findByPlaceholderText("Paste your pairing token here"), "tok");
    await userEvent.click(screen.getByRole("button", { name: /pair/i }));
    await screen.findByText(/did not start/);
    expect(screen.queryByText(NEXT_STEP)).not.toBeInTheDocument();
  });

  it("goes with the pairing's message when the system is unpaired", async () => {
    vi.mocked(api.cloudPair).mockResolvedValue(STARTED);
    vi.mocked(api.cloudUnpair).mockResolvedValue({ status: "unpaired", portal_removed: true });
    await pair();
    expect(screen.getByText(NEXT_STEP)).toBeInTheDocument();

    vi.mocked(api.getCloudStatus).mockResolvedValue(NOT_PAIRED);
    await userEvent.click(await screen.findByRole("button", { name: /^unpair/i }));
    const confirm = screen.getAllByRole("button", { name: /unpair/i }).at(-1)!;
    await userEvent.click(confirm);
    await screen.findByText("Unpaired, and removed from the cloud portal.");
    expect(screen.queryByText(NEXT_STEP)).not.toBeInTheDocument();
  });
});
