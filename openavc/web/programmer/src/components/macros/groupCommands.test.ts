import { describe, it, expect } from "vitest";
import { sharedGroupCommands } from "./groupCommands";

const MARKS = {
  set_stream_key: {
    label: "Set Stream Key",
    params: { channel: { type: "integer" }, key: { type: "string", secret: true, label: "Stream Key" } },
  },
  set_label: { label: "Set Label", params: { text: { type: "string" } } },
};
const PLAIN = {
  set_stream_key: {
    label: "Set Stream Key",
    params: { channel: { type: "integer" }, key: { type: "string", label: "Stream Key" } },
  },
};

describe("the commands a group step offers", () => {
  it("are the commands every member declares", () => {
    expect(Object.keys(sharedGroupCommands([MARKS, PLAIN]))).toEqual(["set_stream_key"]);
    expect(sharedGroupCommands([])).toEqual({});
  });

  it("draw a parameter any member marks secret as a secret, whichever member is listed first", () => {
    for (const order of [[MARKS, PLAIN], [PLAIN, MARKS]]) {
      const key = (sharedGroupCommands(order).set_stream_key.params as Record<string, Record<string, unknown>>).key;
      expect(key.secret).toBe(true);
      expect(key.label).toBe("Stream Key");
    }
  });

  it("leave a parameter no member marks as it is", () => {
    const shared = sharedGroupCommands([PLAIN, PLAIN]);
    expect(shared.set_stream_key).toBe(PLAIN.set_stream_key);
  });
});
