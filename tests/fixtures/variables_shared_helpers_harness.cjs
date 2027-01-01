"use strict";
// Bundles variablesShared.helpers.ts (with the esbuild in openavc/web/programmer/
// node_modules) and exercises the cross-reference helpers behind the
// Variables / Device States "Used By" panels:
//   - scanControlForVars / scanControlForAllKeys read the show/do binding model:
//     show.value / show.look key references, and the action lists under each
//     do.<interaction> (press/release/change/...), so button-action and
//     two-way var/state references are surfaced, not silently dropped.
//   - collectWildcardMatches resolves a wildcard against an arbitrary candidate
//     set, including device-only keys macros/UI never referenced.
// Prints JSON results to stdout; the Python wrapper skips when the Node
// toolchain or esbuild is absent.
const path = require("path");

const helpersPath = process.argv[2];

const esbuild = require("esbuild");
const built = esbuild.buildSync({
  entryPoints: [helpersPath],
  bundle: true,
  format: "cjs",
  platform: "node",
  write: false,
  logLevel: "silent",
});
const code = built.outputFiles[0].text;
const moduleObj = { exports: {} };
const fn = new Function("exports", "require", "module", "__filename", "__dirname", code);
fn(moduleObj.exports, require, moduleObj, helpersPath, path.dirname(helpersPath));
const V = moduleObj.exports;

const collectVars = (bindings) => {
  const found = [];
  V.scanControlForVars({ bindings }, (id) => found.push(id));
  return found;
};
const collectAllKeys = (bindings) => {
  const found = [];
  V.scanControlForAllKeys({ bindings }, (key) => found.push(key));
  return found;
};

const results = {};

// --- do.<interaction> action lists are scanned ----------------------

// A button whose do.press is an array with a Set Variable action — the action's
// var reference is surfaced.
results.h126_array_press_var_found = (() => {
  const ids = collectVars({
    do: { press: [{ action: "state.set", key: "var.lights", value: true }] },
  });
  return { pass: ids.includes("lights"), detail: ids };
})();

// Multiple actions across multiple do interactions — every var reference is surfaced.
results.h126_array_multi_action = (() => {
  const ids = collectVars({
    do: {
      press: [
        { action: "device.command", device: "amp", command: "on" },
        { action: "state.set", key: "var.scene", value: "movie" },
      ],
      release: [{ action: "state.set", key: "var.held", value: false }],
    },
  });
  return { pass: ids.includes("scene") && ids.includes("held"), detail: ids };
})();

// value_map nested inside a do.change action still resolves.
results.h126_array_value_map = (() => {
  const ids = collectVars({
    do: {
      change: [
        {
          action: "value_map",
          map: { a: { action: "state.set", key: "var.mode", value: 1 } },
        },
      ],
    },
  });
  return { pass: ids.includes("mode"), detail: ids };
})();

// A live name, the control's own or one of its rows', is a use of its key.
results.live_names_are_uses = (() => {
  const pick = {
    bindings: { show: { label: { key: "var.room" } } },
    options: [{ label: "One", value: "1", label_key: "var.first" }, { label: "var.not", value: "2", label_key: "device.sw.input.2.name" }],
  };
  const found = { vars: [], keys: [] };
  V.scanControlForVars(pick, (id, detail) => found.vars.push([id, detail]));
  V.scanControlForAllKeys(pick, (key) => found.keys.push(key));
  const want = {
    vars: [["room", "Live name"], ["first", "Live name of an option"]],
    keys: ["var.room", "var.first", "device.sw.input.2.name"],
  };
  return { pass: JSON.stringify(found) === JSON.stringify(want), detail: found };
})();

// scanControlForAllKeys gets device.* keys out of a do action list too.
results.h126_array_allkeys_device = (() => {
  const keys = collectAllKeys({
    do: { press: [{ action: "state.set", key: "device.proj.power", value: "on" }] },
  });
  return { pass: keys.includes("device.proj.power"), detail: keys };
})();

// A do.<interaction> holding a single action object (not wrapped in an array)
// still resolves — asActionList tolerates both shapes.
results.h126_legacy_object_still_works = (() => {
  const ids = collectVars({
    do: { press: { action: "state.set", key: "var.legacy", value: 1 } },
  });
  return { pass: ids.includes("legacy"), detail: ids };
})();

// Two-way variable binding lives at show.value with write_back; the var ref is
// found from the value source.
results.h126_two_way_binding = (() => {
  const ids = collectVars({ show: { value: { key: "var.vol", write_back: true } } });
  return { pass: ids.includes("vol"), detail: ids };
})();

// --- wildcard matches device-only candidate keys --------------------

// A script subscribing to one device's properties ("device.proj.*") must
// annotate that device's state keys even when no macro/UI references them — the
// fix matches the wildcard against the known device-key set, not just the
// macro/UI-seeded keys.
results.l103_wildcard_matches_device_keys = (() => {
  const hits = V.collectWildcardMatches("device.proj.*", [
    "device.proj.power",
    "device.proj.input",
    "var.lights",
    "device.amp.mute",
  ]);
  return {
    pass:
      hits.includes("device.proj.power") &&
      hits.includes("device.proj.input") &&
      !hits.includes("device.amp.mute") &&
      !hits.includes("var.lights"),
    detail: hits,
  };
})();

results.l103_wildcard_segment_scoped = (() => {
  const hits = V.collectWildcardMatches("device.*.power", [
    "device.proj.power",
    "device.amp.volume",
  ]);
  return { pass: hits.length === 1 && hits[0] === "device.proj.power", detail: hits };
})();

// --- a var.* wildcard matches the project's variables ----------
results.varmap_wildcard_matches_vars = (() => {
  const hits = V.collectWildcardMatches("var.*", ["var.vol", "var.scene", "device.amp.mute"]);
  return {
    pass:
      hits.includes("var.vol") &&
      hits.includes("var.scene") &&
      !hits.includes("device.amp.mute"),
    detail: hits,
  };
})();

// --- plugin-action params carry runtime-resolved $var refs ----------
// The macro engine resolves $var in device.command, group.command, AND any
// plugin-registered action's params, but not in the other built-ins. The
// variable rename rewrite + "Used By" scan gate on this predicate, so a var
// referenced only from a plugin-action param is rewritten/counted, not dropped.
results.m277_plugin_action_params_resolve_vars = (() => {
  try {
    const resolves = ["device.command", "group.command", "acme.dim", "widgetplugin.pulse"];
    const skips = ["delay", "state.set", "event.emit", "macro", "conditional", "wait_until", "ui.navigate"];
    const resolvesOk = resolves.every((a) => V.stepParamsResolveVars(a) === true);
    const skipsOk = skips.every((a) => V.stepParamsResolveVars(a) === false);
    const emptyOk = V.stepParamsResolveVars("") === false && V.stepParamsResolveVars(undefined) === false;
    return { pass: resolvesOk && skipsOk && emptyOk, detail: { resolvesOk, skipsOk, emptyOk } };
  } catch (e) {
    return { pass: false, detail: `threw: ${e}` };
  }
})();

process.stdout.write(JSON.stringify(results));
