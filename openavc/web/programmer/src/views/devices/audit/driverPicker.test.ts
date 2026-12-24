import { describe, expect, it } from "vitest";
import type { CommunityDriver, DriverInfo, InstalledDriver } from "../../../api/types";
import {
  buildDriverOptions,
  driversFor,
  installState,
  manufacturers,
  listedModel,
  matchModel,
  modelNamedIn,
  modelsFor,
  optionConfidence,
  preselect,
  returningPick,
} from "./driverPicker";

function catalogDriver(partial: Partial<CommunityDriver>): CommunityDriver {
  return {
    id: "acme_x",
    name: "Acme X",
    file: "utility/acme_x.avcdriver",
    format: "avcdriver",
    category: "utility",
    manufacturer: "Acme",
    version: "1.0.0",
    author: "",
    transport: "tcp",
    verified: false,
    description: "",
    ...partial,
  };
}

const CATALOG: CommunityDriver[] = [
  catalogDriver({
    id: "acme_display",
    name: "Acme Display",
    version: "1.2.0",
    verified: true,
    compatible_models: [
      { manufacturer: "Acme", models: ["W-100", "W-200"], confidence: "full" },
    ],
  }),
  catalogDriver({
    id: "generic_visca",
    name: "Generic VISCA",
    manufacturer: "Generic",
    compatible_models: [
      { manufacturer: "Generic", models: ["Any VISCA"], confidence: "partial" },
      { manufacturer: "Acme", models: ["W-100"], confidence: "untested" },
    ],
  }),
  catalogDriver({
    id: "acme_new",
    name: "Acme New",
    min_platform_version: "9.0.0",
    compatible_models: [{ manufacturer: "Acme", models: ["W-300"], confidence: "untested" }],
  }),
  catalogDriver({ id: "acme_old", name: "Acme Old", deprecated: true }),
];

const REGISTERED = [
  { id: "acme_display", name: "Acme Display", manufacturer: "Acme", category: "utility", version: "1.1.0" },
  { id: "bench_widget", name: "Bench Widget", manufacturer: "Workbench", category: "utility", version: "0.1.0" },
  { id: "generic_tcp", name: "Generic TCP", manufacturer: "Generic", category: "utility", version: "1.0.0" },
] as DriverInfo[];

const INSTALLED = [
  { id: "acme_display", name: "Acme Display", format: "avcdriver", filename: "x", version: "1.1.0" },
  { id: "bench_widget", name: "Bench Widget", format: "python", filename: "y", version: "0.1.0" },
] as InstalledDriver[];

const options = buildDriverOptions(CATALOG, REGISTERED, INSTALLED, "0.33.0");

describe("building the lists", () => {
  it("lists a driver under each manufacturer it names, and the ones the catalog lacks", () => {
    expect(manufacturers(options)).toEqual(["Acme", "Generic", "Workbench"]);
    const bench = options.find((o) => o.id === "bench_widget");
    expect(bench?.source).toBe("imported");
    expect(options.find((o) => o.id === "generic_tcp")?.source).toBe("built_in");
    // A deprecated driver is offered only when it is installed.
    expect(options.some((o) => o.id === "acme_old")).toBe(false);
  });

  it("lists each manufacturer's models once", () => {
    expect(modelsFor(options, "acme")).toEqual(["W-100", "W-200", "W-300"]);
  });

  it("puts the manufacturer's own driver before a general one", () => {
    expect(driversFor(options, "Acme", "W-100").map((o) => o.id)).toEqual([
      "acme_display",
      "generic_visca",
    ]);
    expect(driversFor(options, "Acme", null).map((o) => o.id)).toEqual([
      "acme_display",
      "acme_new",
      "generic_visca",
    ]);
  });

  it("says what installing each would take", () => {
    const byId = (id: string) => options.find((o) => o.id === id && !o.isVia)!;
    expect(installState(byId("acme_display"))).toBe("update");
    expect(byId("acme_display").updateAvailable).toBe(true);
    expect(installState(byId("acme_new"))).toBe("blocked");
    expect(byId("acme_new").blockedBy).toBe("9.0.0");
    expect(installState(byId("generic_visca"))).toBe("install");
    expect(installState(byId("bench_widget"))).toBe("installed");
  });
});

describe("the first selection", () => {
  it("starts from the verdict's driver under the manufacturer the device reported", () => {
    expect(
      preselect(options, "generic_visca", [], { manufacturer: "ACME", model: "W-100 v2.1" }),
    ).toEqual({ brand: "Acme", model: "W-100", driverId: "generic_visca" });
    expect(preselect(options, null, ["acme_display"], {})).toEqual({
      brand: "Acme",
      model: null,
      driverId: "acme_display",
    });
    expect(preselect(options, null, [], { manufacturer: "Acme" })).toBeNull();
  });

  it("matches a reported model that carries more than the model", () => {
    expect(matchModel(["DM75E", "DM75"], "DM75E AllShare1.0")).toBe("DM75E");
    expect(matchModel(["W-100"], "w-100")).toBe("W-100");
    expect(matchModel(["W-100"], "W-1000")).toBeNull();
    expect(matchModel(["W-100"], "")).toBeNull();
  });

  it("picks the model the identification reply names when nothing reported one", () => {
    const models = ["Widget Series 352", "Widget Series 352D", "Widget Series 704D"];
    expect(modelNamedIn(models, ['/acme/modelID "Widget Series Model 352D"\n'])).toBe(
      "Widget Series 352D",
    );
    // 352 is not a word of that reply, so the analog model is not named.
    expect(modelNamedIn(["Widget Series 352"], ["Widget Series Model 352D"])).toBeNull();
    // Two models named as specifically: neither is picked.
    expect(modelNamedIn(["W-100", "W-200"], ["W 100 W 200"])).toBeNull();
    expect(modelNamedIn(models, [])).toBeNull();
    // A greeting that names only the part number in a listing's parentheses
    // (seen on the bench: a controller's "Welcome To TAV-...-CLTPRO").
    const listed = ["Widget Control Pro (ACM-WDG-CTLPRO)", "Widget Control (ACM-WDG-CTL)"];
    expect(modelNamedIn(listed, ["\r\n====\r\nWelcome To ACM-WDG-CTLPRO Terminal\r\n"])).toBe(
      "Widget Control Pro (ACM-WDG-CTLPRO)",
    );
    expect(modelNamedIn(listed, ["Welcome To ACM-WDG Terminal"])).toBeNull();
    expect(
      preselect(options, "generic_visca", [], { manufacturer: "Acme" }, ["Acme W-100 ready"]),
    ).toEqual({ brand: "Acme", model: "W-100", driverId: "generic_visca" });
  });
});

describe("coming back to the step", () => {
  it("shows the driver chosen before it connected, under what was entered", () => {
    expect(
      returningPick(options, { manufacturer: "acme", model: "w-200" }, "acme_display", false),
    ).toEqual({ brand: "Acme", model: "W-200", typedModel: "", driverId: "acme_display" });
  });

  it("keeps a model typed in because it was not listed", () => {
    expect(returningPick(options, { manufacturer: "Acme", model: "W-900" }, "acme_display", false)).toEqual({
      brand: "Acme",
      model: null,
      typedModel: "W-900",
      driverId: "acme_display",
    });
  });

  it("shows the make and model after the answer that there is no driver", () => {
    expect(returningPick(options, { manufacturer: "Acme", model: "" }, null, true)).toEqual({
      brand: "Acme",
      model: "",
      typedModel: "",
      driverId: "",
    });
  });

  it("starts from the network check on a first visit and after another driver", () => {
    expect(returningPick(options, undefined, null, false)).toBeNull();
    expect(returningPick(options, { manufacturer: "Acme", model: "W-100" }, null, false)).toBeNull();
    expect(returningPick(options, { manufacturer: "Nobody", model: "" }, "acme_display", false)).toBeNull();
  });
});

describe("a model spelled another way", () => {
  const spelled = buildDriverOptions(
    [
      catalogDriver({
        id: "acme_a", name: "Acme A",
        compatible_models: [{ manufacturer: "Acme", models: ["DLP-100", "SQ-5"], confidence: "full" }],
      }),
      catalogDriver({
        id: "acme_b", name: "Acme B",
        compatible_models: [{ manufacturer: "Acme", models: ["DLP 100", "SQ5+"], confidence: "untested" }],
      }),
    ],
    [], [], "1.0.0",
  );

  it("is the listed model, and a plus is another product", () => {
    expect(listedModel(spelled, "Acme", "dlp100")).toBe("DLP-100");
    expect(listedModel(spelled, "Acme", "sq 5")).toBe("SQ-5");
    expect(listedModel(spelled, "Acme", "sq 5+")).toBe("SQ5+");
    expect(listedModel(spelled, "Acme", "DLP-1000")).toBeNull();
    expect(listedModel(spelled, "Acme", "")).toBeNull();
  });

  it("is listed once, with every driver that lists it and each one's confidence", () => {
    expect(modelsFor(spelled, "Acme")).toEqual(["DLP-100", "SQ-5", "SQ5+"]);
    const drivers = driversFor(spelled, "Acme", "DLP-100");
    expect(drivers.map((d) => [d.id, optionConfidence(d, "DLP-100")])).toEqual([
      ["acme_a", "full"],
      ["acme_b", "untested"],
    ]);
  });

  it("is selected when the device reports it, and on coming back to the step", () => {
    expect(matchModel(["DLP-100"], "DLP 100")).toBe("DLP-100");
    expect(
      returningPick(spelled, { manufacturer: "Acme", model: "dlp 100" }, "acme_a", false),
    ).toEqual({ brand: "Acme", model: "DLP-100", typedModel: "", driverId: "acme_a" });
  });
});

describe("the confidence a driver row shows", () => {
  const split = catalogDriver({
    id: "acme_amp",
    name: "Acme Amp",
    compatible_models: [
      { manufacturer: "Acme", models: ["A-84", "A-352D"], confidence: "untested" },
      { manufacturer: "Acme", models: ["A-352D"], confidence: "full" },
    ],
  });
  const [option] = buildDriverOptions([split], [], [], "1.0.0");

  it("is the chosen model's, not the first group's", () => {
    expect(optionConfidence(option, "A-352D")).toBe("full");
    expect(optionConfidence(option, "a-84")).toBe("untested");
  });
  it("is nothing for a model the driver does not list, or with no model chosen", () => {
    expect(optionConfidence(option, "A-999")).toBeNull();
    expect(optionConfidence(option, null)).toBeNull();
  });
});
