import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// Video Panel picks a new stream's id from its name: a second "Front Door"
// is front_door_2. Add Stream sends the name and a blank id unless one was
// typed, and says the id the plugin picked.

const FRONT_DOOR = {
  stream_id: "front_door",
  name: "Front Door",
  rtsp_url: "rtsp://192.0.2.50:554/stream1",
  username: "",
  password: "",
  codec_hint: "h264",
  transcode: "auto",
  hardware_accel: "auto",
  status: "idle",
};

vi.mock("../../api/streamsClient", () => ({
  listStreams: vi.fn(),
  createStream: vi.fn(),
  updateStream: vi.fn(async () => ({})),
  deleteStream: vi.fn(),
  probeStream: vi.fn(async () => ({ success: true, codec: "h264" })),
  fetchSnapshot: vi.fn(),
  errorMessage: (e: unknown) => String(e),
}));
vi.mock("../../store/projectStore", () => ({
  useProjectStore: { getState: () => ({ load: vi.fn(async () => {}) }) },
}));
vi.mock("../../store/connectionStore", () => ({
  useConnectionStore: (selector: (s: { liveState: Record<string, unknown> }) => unknown) =>
    selector({ liveState: {} }),
}));
vi.mock("../../store/toastStore", () => ({ showError: vi.fn(), showSuccess: vi.fn() }));

import * as streamsApi from "../../api/streamsClient";
import { showSuccess } from "../../store/toastStore";
import { VideoStreamsSection } from "./VideoStreamsSection";

beforeEach(() => {
  vi.mocked(streamsApi.listStreams).mockResolvedValue([{ ...FRONT_DOOR }]);
  vi.mocked(streamsApi.createStream).mockReset();
  vi.mocked(streamsApi.updateStream).mockClear();
  vi.mocked(showSuccess).mockClear();
});

async function openAdd(name: string) {
  render(<VideoStreamsSection embedded />);
  await screen.findByText("front_door");
  await userEvent.click(screen.getByRole("button", { name: /Add Stream/ }));
  const dialog = screen.getByRole("dialog");
  // The dialog puts focus in its first field a frame after it opens; typing
  // before then can lose letters to that frame.
  await new Promise<void>((done) => requestAnimationFrame(() => done()));
  await userEvent.type(within(dialog).getByPlaceholderText("Front Door"), name);
  await userEvent.type(
    within(dialog).getByPlaceholderText(/^rtsp:\/\/192\.168\.1\.50/),
    "rtsp://192.0.2.51:554/stream1",
  );
  return dialog;
}

const added = () => vi.mocked(streamsApi.createStream).mock.calls[0][0];

describe("Add Stream", () => {
  it("sends the name and a blank id, and says the id Video Panel picked", async () => {
    vi.mocked(streamsApi.createStream).mockResolvedValue({ ...FRONT_DOOR, stream_id: "front_door_2" });
    const dialog = await openAdd("Front Door");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Stream" }));
    await waitFor(() => expect(streamsApi.createStream).toHaveBeenCalledTimes(1));
    expect(added().name).toBe("Front Door");
    expect(added().stream_id).toBe("");
    expect(showSuccess).toHaveBeenCalledWith("Stream added. Its ID is front_door_2.");
  });

  it("sends an id the integrator typed", async () => {
    vi.mocked(streamsApi.createStream).mockResolvedValue({ ...FRONT_DOOR, stream_id: "door_west" });
    const dialog = await openAdd("Front Door");
    const idBox = within(dialog).getByPlaceholderText("Made from the name");
    expect((idBox as HTMLInputElement).value).toBe("");
    await userEvent.type(idBox, "door_west");
    await userEvent.click(within(dialog).getByRole("button", { name: "Add Stream" }));
    await waitFor(() => expect(streamsApi.createStream).toHaveBeenCalledTimes(1));
    expect(added().stream_id).toBe("door_west");
  });
});

describe("Edit Stream", () => {
  it("an id box left empty keeps the id", async () => {
    render(<VideoStreamsSection embedded />);
    await userEvent.click(await screen.findByTitle("Edit"));
    const dialog = screen.getByRole("dialog");
    const idBox = within(dialog).getByDisplayValue("front_door");
    await userEvent.clear(idBox);
    expect((idBox as HTMLInputElement).placeholder).toBe("front_door");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(streamsApi.updateStream).toHaveBeenCalledTimes(1));
    const [id, sent] = vi.mocked(streamsApi.updateStream).mock.calls[0];
    expect(id).toBe("front_door");
    expect(sent.stream_id).toBe("");
  });
});
