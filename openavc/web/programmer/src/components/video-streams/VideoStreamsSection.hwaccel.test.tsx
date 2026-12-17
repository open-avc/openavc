import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

// Edit Stream offers every encoder Video Panel's transcoder takes, so a
// stream set to one shows it rather than falling back to the first choice.

const STREAM = {
  stream_id: "front_door",
  name: "Front Door",
  rtsp_url: "rtsp://192.0.2.50:554/stream1",
  username: "",
  password: "",
  codec_hint: "h265",
  transcode: "auto",
  hardware_accel: "videotoolbox",
  status: "idle",
};

vi.mock("../../api/streamsClient", () => ({
  listStreams: vi.fn(),
  createStream: vi.fn(async () => ({})),
  updateStream: vi.fn(async () => ({})),
  deleteStream: vi.fn(),
  probeStream: vi.fn(async () => ({ success: true, codec: "h265" })),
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
import { VideoStreamsSection } from "./VideoStreamsSection";

beforeEach(() => {
  vi.mocked(streamsApi.listStreams).mockResolvedValue([{ ...STREAM }]);
});

async function hardwareAcceleration(): Promise<HTMLSelectElement> {
  render(<VideoStreamsSection embedded />);
  await userEvent.click(await screen.findByTitle("Edit"));
  // The editor's labels sit beside their control rather than naming it.
  return screen.getByText("Hardware acceleration").parentElement!.querySelector("select")!;
}

describe("Edit Stream's hardware acceleration", () => {
  it("offers every encoder the transcoder takes", async () => {
    const select = await hardwareAcceleration();
    expect([...select.options].map((o) => o.value)).toEqual([
      "auto",
      "none",
      "qsv",
      "nvenc",
      "amf",
      "mf",
      "vaapi",
      "v4l2m2m",
      "videotoolbox",
    ]);
  });

  it("shows a stream's VideoToolbox choice as it is saved", async () => {
    const select = await hardwareAcceleration();
    expect(select.value).toBe("videotoolbox");
  });
});
