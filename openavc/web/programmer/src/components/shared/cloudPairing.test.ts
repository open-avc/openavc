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

  it("draws a first try still under way as connecting, never as a fault", () => {
    const first = status({
      state: "connecting",
      enabled: true,
      state_label: "Connecting…",
      state_sentence: "Connecting to OpenAVC Cloud.",
    });
    expect(cloudPaired(first)).toBe(true);
    expect(cloudTone(first)).toBe("connecting");
    expect(cloudLabel(first)).toBe("Connecting…");
    expect(cloudSentence(first)).toBe("Connecting to OpenAVC Cloud.");
  });

  it("draws a connection being tried again as a fault with its sentence", () => {
    const trying = status({
      state: "retrying",
      enabled: true,
      state_label: "Disconnected",
      state_sentence: "This system is trying to reach the cloud.",
    });
    expect(cloudTone(trying)).toBe("faulted");
    expect(cloudLabel(trying)).toBe("Disconnected");
    expect(cloudSentence(trying)).toBe("This system is trying to reach the cloud.");
  });

  it("shows no sentence for a system never paired, and draws it as a choice", () => {
    expect(cloudSentence(status({}))).toBe("");
    expect(cloudTone(status({}))).toBe("unset");
  });

  it("says why a system the cloud stopped accepting is not paired, as a fault", () => {
    const refused = status({
      state_label: "Not paired",
      state_sentence: "The cloud no longer accepts this system's key. Pair it again to reconnect.",
      unpaired_reason: "key_refused",
    });
    expect(cloudPaired(refused)).toBe(false);
    expect(cloudTone(refused)).toBe("faulted");
    expect(cloudLabel(refused)).toBe("Not paired");
    expect(cloudSentence(refused)).toBe(refused.state_sentence);
  });
});
