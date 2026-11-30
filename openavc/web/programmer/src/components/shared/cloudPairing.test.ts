import { describe, expect, it } from "vitest";

import type { CloudStatus } from "../../api/systemClient";
import { cloudLabel, cloudPaired, cloudSentence, cloudTone } from "./cloudPairing";

function status(over: Partial<CloudStatus>): CloudStatus {
  return {
    enabled: false,
    connected: false,
    state: "not_paired",
    state_label: "Not set up",
    state_sentence: "",
    system_id: "",
    endpoint: "",
    default_cloud_api_url: "https://cloud.example.net",
    ...over,
  };
}

describe("cloudPairing", () => {
  it("reads no answer yet as not paired", () => {
    for (const s of [null, undefined]) {
      expect(cloudPaired(s)).toBe(false);
      expect(cloudTone(s)).toBe("unset");
      expect(cloudLabel(s)).toBe("Not set up");
      expect(cloudSentence(s)).toBe("");
    }
  });

  it("takes paired from the state, not from a system id", () => {
    // A system paired through the environment, its id the agent's.
    const env = status({ state: "connected", state_label: "Connected", enabled: true, connected: true });
    expect(cloudPaired(env)).toBe(true);
    expect(cloudTone(env)).toBe("connected");
    expect(cloudLabel(env)).toBe("Connected");
  });

  it("draws a stop in the server's words", () => {
    const stopped = status({
      state: "stopped",
      enabled: true,
      state_label: "Not encrypted",
      state_sentence: "This cloud address is not encrypted, so this system will not connect to it.",
      stop_reason: "insecure_endpoint",
    });
    expect(cloudPaired(stopped)).toBe(true);
    expect(cloudTone(stopped)).toBe("faulted");
    expect(cloudLabel(stopped)).toBe("Not encrypted");
    expect(cloudSentence(stopped)).toBe(stopped.state_sentence);
  });

  it("draws a connection still being tried as a fault with its sentence", () => {
    const trying = status({
      state: "connecting",
      enabled: true,
      state_label: "Disconnected",
      state_sentence: "This system is trying to reach the cloud.",
    });
    expect(cloudTone(trying)).toBe("faulted");
    expect(cloudLabel(trying)).toBe("Disconnected");
    expect(cloudSentence(trying)).toBe("This system is trying to reach the cloud.");
  });

  it("shows no sentence for a system that is not paired", () => {
    expect(cloudSentence(status({ state_sentence: "ignored" }))).toBe("");
  });
});
