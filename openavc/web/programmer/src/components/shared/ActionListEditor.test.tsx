import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { ActionTestButton } from "./ActionListEditor";
import { eventTokensFor } from "../ui-builder/BindingEditor/eventTokens";
import { ApiError, SERVER_NOT_ANSWERING } from "../../api/errors";

/**
 * The Test button's whole job is explaining a refusal to somebody who does not
 * read JSON. The server already sends the sentence they need; this pins that
 * the button shows that sentence and not the transport envelope around it.
 */

vi.mock("../../api/restClient", () => ({
  sendCommand: vi.fn(),
  executeMacro: vi.fn(),
  getDevice: vi.fn(),
}));

vi.mock("../../store/toastStore", () => ({
  showError: vi.fn(),
  showSuccess: vi.fn(),
}));

import * as api from "../../api/restClient";
import { showError, showSuccess } from "../../store/toastStore";

const action = {
  action: "device.command",
  device: "dsp1",
  command: "set_fader",
  params: { level: 5 },
};

describe("the Test button on an action", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("shows the server's sentence when the device refuses the command", async () => {
    // Exactly what POST /api/devices/dsp1/command answers when a required
    // param is missing.
    vi.mocked(api.sendCommand).mockRejectedValue(
      new ApiError(400, '{"detail":"Set Fader: Channel is required."}'),
    );

    render(<ActionTestButton action={action} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(showError).toHaveBeenCalledWith(
      "Test failed: Set Fader: Channel is required.",
    );
    // The envelope is the part an integrator cannot act on.
    const shown = vi.mocked(showError).mock.calls[0][0];
    expect(shown).not.toContain("ApiError");
    expect(shown).not.toContain("API 400");
    expect(shown).not.toContain("detail");
  });

  it("sends a real color for a picked one, and says which", async () => {
    vi.mocked(api.sendCommand).mockResolvedValue({ success: true } as never);
    const picked = { ...action, command: "set_color", params: { red: "$red", green: "$green", blue: "$blue" } };

    render(<ActionTestButton action={picked} eventTokens={eventTokensFor({ type: "color_picker" }, "change")} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(api.sendCommand).toHaveBeenCalledWith("dsp1", "set_color", { red: 255, green: 128, blue: 0 }, []);
    expect(showSuccess).toHaveBeenCalledWith("Command sent, with orange as the picked color");
    expect(showError).not.toHaveBeenCalled();
  });

  it("sends no made-up value for a control that is not a Color Picker", async () => {
    vi.mocked(api.getDevice).mockResolvedValue({ commands: {} } as never);

    render(<ActionTestButton action={{ ...action, params: { level: "$value" } }} eventTokens={eventTokensFor({ type: "slider" }, "change")} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(api.sendCommand).not.toHaveBeenCalled();
    expect(vi.mocked(showError).mock.calls[0][0]).toContain('uses $value, which only has a value when the panel control fires');
  });

  it("still says something useful when the failure is not an API error", async () => {
    vi.mocked(api.sendCommand).mockRejectedValue(new TypeError("Failed to fetch"));

    render(<ActionTestButton action={action} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(showError).toHaveBeenCalledWith(`Test failed: ${SERVER_NOT_ANSWERING}`);
  });

  it("reports the command as sent when the device takes it", async () => {
    vi.mocked(api.sendCommand).mockResolvedValue({ success: true } as never);

    render(<ActionTestButton action={action} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(showSuccess).toHaveBeenCalledWith("Command sent");
    expect(showError).not.toHaveBeenCalled();
  });

  it("names a value saved on this system, so the server fills it in", async () => {
    vi.mocked(api.sendCommand).mockResolvedValue({ success: true } as never);
    const marker = "<saved on this system #0123456789abcdef>";
    const keyed = { action: "device.command", device: "enc1", command: "set_key",
                    params: { channel: 1, key: marker } };

    render(<ActionTestButton action={keyed} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(api.sendCommand).toHaveBeenCalledWith("enc1", "set_key", { channel: 1, key: marker }, ["key"]);
    expect(showSuccess).toHaveBeenCalledWith("Command sent");
  });
});

describe("the Test button on a macro action", () => {
  const macroAction = { action: "macro", macro: "lights_on" };

  beforeEach(() => {
    vi.clearAllMocks();
  });

  // It said "Macro triggered" whatever the run did: a macro whose steps all
  // failed, or one that never started, read as a success.
  it("says the macro did not start, and why", async () => {
    vi.mocked(api.executeMacro).mockResolvedValue({
      status: "skipped",
      macro_id: "lights_on",
      code: "macro_cooldown",
      message: "The macro's Cooldown (5 seconds) had not passed since it last started.",
    });

    render(<ActionTestButton action={macroAction} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(showError).toHaveBeenCalledWith(
      "The macro didn't start. The macro's Cooldown (5 seconds) had not passed since it last started.",
    );
    expect(showSuccess).not.toHaveBeenCalled();
  });

  it("says a run whose steps failed did not go cleanly", async () => {
    vi.mocked(api.executeMacro).mockResolvedValue({ status: "failed", macro_id: "lights_on" });

    render(<ActionTestButton action={macroAction} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(vi.mocked(showError).mock.calls[0][0]).toContain("some of its steps didn't");
    expect(showSuccess).not.toHaveBeenCalled();
  });

  it("confirms a run that went cleanly", async () => {
    vi.mocked(api.executeMacro).mockResolvedValue({ status: "completed", macro_id: "lights_on" });

    render(<ActionTestButton action={macroAction} />);
    await userEvent.click(screen.getByRole("button", { name: /Test/ }));

    expect(showSuccess).toHaveBeenCalledWith("Macro triggered");
    expect(showError).not.toHaveBeenCalled();
  });
});
