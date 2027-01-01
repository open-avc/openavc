import { beforeEach, describe, expect, it, vi } from "vitest";
import type { ProjectConfig } from "./types";

const request = vi.hoisted(() => vi.fn());
vi.mock("./base", () => ({ request }));

const ONE = "device.switch.input.001.name";
const WORDS = ["input 1", "source 1"];
const project = (typed?: string, driver = "acme_switch") => ({
  devices: [{ id: "switch", driver, child_entities: typed ? { input: { "001": { label: typed } } } : undefined }],
}) as unknown as ProjectConfig;
const answers = (beside: object) => request.mockResolvedValueOnce({ names: { [ONE]: beside } });
const askedFor = () => request.mock.calls.map(([, sent]) => JSON.parse(sent.body).keys);

let besideNamesOf: typeof import("./liveNames").besideNamesOf;
beforeEach(async () => {
  vi.resetModules();
  request.mockReset();
  ({ besideNamesOf } = await import("./liveNames"));
});

describe("what a panel is sent beside a live name, for the canvas", () => {
  it("is asked once for a key, and not for one that is no child entity's", async () => {
    answers({ not_names: WORDS });
    expect(await besideNamesOf(project(), [ONE, ONE, "var.source", "device.switch.power"])).toEqual(new Map([[ONE, { not_names: WORDS }]]));
    expect(await besideNamesOf(project(), [ONE])).toEqual(new Map([[ONE, { not_names: WORDS }]]));
    expect(askedFor()).toEqual([[ONE]]);
  });

  it("is asked again when the name typed in the project or the device's driver changes", async () => {
    answers({ not_names: WORDS });
    await besideNamesOf(project(), [ONE]);
    answers({ not_names: WORDS, typed: "Lectern" });
    expect((await besideNamesOf(project(" Lectern "), [ONE])).get(ONE)?.typed).toBe("Lectern");
    answers({ not_names: ["in 1"] });
    expect((await besideNamesOf(project(undefined, "acme_other"), [ONE])).get(ONE)?.not_names).toEqual(["in 1"]);
    await besideNamesOf(project("Lectern"), [ONE]);
    expect(request).toHaveBeenCalledTimes(3);
  });

  it("is not kept from a platform that has not taken the name just typed", async () => {
    answers({ not_names: WORDS });
    await besideNamesOf(project("Lectern"), [ONE]);
    answers({ not_names: WORDS, typed: "Lectern" });
    expect((await besideNamesOf(project("Lectern"), [ONE])).get(ONE)?.typed).toBe("Lectern");
  });

  it("is nothing where the platform cannot be asked, and is asked for again", async () => {
    request.mockRejectedValueOnce(new Error("offline"));
    expect(await besideNamesOf(project(), [ONE])).toEqual(new Map([[ONE, {}]]));
    answers({ not_names: WORDS });
    expect((await besideNamesOf(project(), [ONE])).get(ONE)).toEqual({ not_names: WORDS });
  });
});
