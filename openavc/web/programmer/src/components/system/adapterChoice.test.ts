import { describe, it, expect } from "vitest";
import type { NetworkInterface } from "../../api/systemClient";
import {
  adapterName,
  adapterOptions,
  interfaceLabel,
  listenChoiceFor,
  listenHelp,
  listenValue,
  matchInterface,
  ownScreenOpensProgrammer,
  restartPlan,
  sameListenChoice,
  serverNameFor,
  valueForIdentity,
} from "./adapterChoice";

const ETHERNET: NetworkInterface = {
  name: "Ethernet", mac: "50-EB-F6-D2-FC-29",
  addresses: [{ ip: "10.20.30.5", subnet: "10.20.30.0/24" }], link: true, has_address: true,
};
const WIFI: NetworkInterface = {
  name: "Wi-Fi", mac: "F0-57-A6-A8-D4-0F",
  addresses: [{ ip: "192.168.1.40", subnet: "192.168.1.0/24" }], link: true, has_address: true,
};
const UNPLUGGED: NetworkInterface = {
  name: "Ethernet 2", mac: "00-11-22-33-44-55", addresses: [], link: false, has_address: false,
};

describe("matchInterface", () => {
  it("finds an adapter by MAC whatever its separators, before its name", () => {
    // A renamed adapter keeps its MAC.
    expect(matchInterface({ name: "Renamed", mac: "50:eb:f6:d2:fc:29" }, [WIFI, ETHERNET])).toBe(ETHERNET);
  });

  it("then by name", () => {
    // A replaced network card keeps its connection name on Windows.
    expect(matchInterface({ name: "wi-fi", mac: "aa-aa-aa-aa-aa-aa" }, [ETHERNET, WIFI])).toBe(WIFI);
  });

  it("matches an address only to the adapter holding it", () => {
    expect(matchInterface({ address: "192.168.1.40" }, [ETHERNET, WIFI])).toBe(WIFI);
    expect(matchInterface({ address: "192.0.2.77" }, [ETHERNET, WIFI])).toBeUndefined();
  });

  it("tells adapters apart by name when the system reports no MAC", () => {
    // Appliance hardware lists its adapters without one.
    const eth0: NetworkInterface = {
      name: "eth0", mac: "",
      addresses: [{ ip: "192.168.4.61", subnet: "192.168.4.0/22" }], link: true, has_address: true,
    };
    const wlan0: NetworkInterface = {
      name: "wlan0", mac: "",
      addresses: [{ ip: "10.0.0.8", subnet: "10.0.0.0/24" }], link: true, has_address: true,
    };
    const options = adapterOptions([eth0, wlan0], null);
    expect(new Set(options.map((o) => o.value)).size).toBe(2);
    expect(matchInterface({ name: "wlan0", mac: "" }, [eth0, wlan0])).toBe(wlan0);
    expect(valueForIdentity({ name: "wlan0", mac: "" }, [eth0, wlan0])).toBe(options[1].value);
  });
});

describe("the adapter list", () => {
  it("lists each adapter by name and current address", () => {
    expect(interfaceLabel(ETHERNET)).toBe("Ethernet · 10.20.30.5 · 10.20.30.0/24");
  });

  it("lists every address of an adapter that has two", () => {
    const two = { ...ETHERNET, addresses: [...ETHERNET.addresses, { ip: "10.20.31.5", subnet: "10.20.31.0/24" }] };
    expect(interfaceLabel(two)).toBe("Ethernet · 10.20.30.5, 10.20.31.5 · 10.20.30.0/24, 10.20.31.0/24");
  });

  it("keeps an adapter that is unplugged or waiting for an address", () => {
    expect(interfaceLabel(UNPLUGGED)).toBe("Ethernet 2 · not connected");
    expect(interfaceLabel({ ...UNPLUGGED, link: true })).toBe("Ethernet 2 · no address yet");
  });

  it("shows the address an adapter gave itself when it holds no other", () => {
    const selfAssigned = {
      ...UNPLUGGED, link: true, link_local: [{ ip: "169.254.7.7", subnet: "169.254.0.0/16" }],
    };
    expect(interfaceLabel(selfAssigned)).toBe("Ethernet 2 · 169.254.7.7 (self-assigned)");
    // Beside another address it is not listed, and with no link not at all.
    expect(interfaceLabel({ ...ETHERNET, link_local: selfAssigned.link_local })).toBe(
      "Ethernet · 10.20.30.5 · 10.20.30.0/24",
    );
    expect(interfaceLabel({ ...selfAssigned, link: false })).toBe("Ethernet 2 · not connected");
  });

  it("keeps a chosen adapter this computer no longer has, so the choice stays visible", () => {
    const options = adapterOptions([WIFI], { name: "Ethernet", mac: ETHERNET.mac });
    expect(options.map((o) => o.label)).toEqual([
      "Wi-Fi · 192.168.1.40 · 192.168.1.0/24",
      "Ethernet · not connected",
    ]);
    expect(valueForIdentity({ name: "Ethernet", mac: ETHERNET.mac }, [WIFI])).toBe(options[1].value);
  });

  it("names an environment address no adapter holds as an address", () => {
    const options = adapterOptions([WIFI], { address: "192.0.2.77" });
    expect(options[1].label).toBe("192.0.2.77 · not on this computer");
  });
});

describe("the name a person sees", () => {
  // A Mac calls its Wi-Fi en0 and Linux its USB adapter enx...; the server
  // sends the name System Settings shows beside it.
  const MAC_WIFI: NetworkInterface = {
    name: "en0", label: "Wi-Fi", mac: "aa-00-00-00-00-00",
    addresses: [{ ip: "192.168.1.228", subnet: "192.168.1.0/24" }], link: true, has_address: true,
  };
  const MAC_BRIDGE: NetworkInterface = {
    name: "bridge0", label: "Thunderbolt Bridge", mac: "aa-00-00-00-05-00",
    addresses: [], link: true, has_address: false,
  };

  it("lists an adapter by its label", () => {
    expect(interfaceLabel(MAC_WIFI)).toBe("Wi-Fi · 192.168.1.228 · 192.168.1.0/24");
    expect(interfaceLabel(MAC_BRIDGE)).toBe("Thunderbolt Bridge · no address yet");
  });

  it("says the label in a sentence and stores the system's name", () => {
    expect(adapterName({ name: "en0", mac: MAC_WIFI.mac }, [MAC_WIFI])).toBe("Wi-Fi");
    const options = adapterOptions([MAC_WIFI], null);
    expect(options[0].identity).toEqual({ name: "en0", mac: MAC_WIFI.mac });
  });

  it("names a chosen adapter that is unplugged as the server last called it", () => {
    const chosen = { name: "en9", mac: "aa-00-00-00-00-09" };
    expect(adapterName(chosen, [MAC_WIFI], "Acme USB LAN")).toBe("Acme USB LAN");
    const options = adapterOptions([MAC_WIFI], chosen, "Acme USB LAN");
    expect(options[1].label).toBe("Acme USB LAN · not connected");
  });

  it("takes the server's name only for the adapter the server resolved", () => {
    // A choice saved for a restart is not named by the one still running.
    const running = { adapter: { name: "en0", mac: MAC_WIFI.mac }, adapter_name: "Wi-Fi" };
    const saved = { name: "en9", mac: "aa-00-00-00-00-09" };
    expect(serverNameFor(saved, running)).toBe("");
    expect(adapterOptions([], saved, serverNameFor(saved, running))[0].label).toBe("en9 · not connected");
    expect(serverNameFor({ name: "en0", mac: "AA:00:00:00:00:00" }, running)).toBe("Wi-Fi");
    expect(serverNameFor(saved, null)).toBe("");
  });

  it("falls back to the system's name where the server sends no label", () => {
    expect(interfaceLabel({ ...MAC_WIFI, label: undefined })).toBe("en0 · 192.168.1.228 · 192.168.1.0/24");
    expect(adapterName({ name: "en9" }, [MAC_WIFI])).toBe("en9");
  });
});

describe("Accept connections from", () => {
  it("round-trips each choice through the list", () => {
    const options = adapterOptions([ETHERNET, WIFI], null);
    expect(listenChoiceFor(listenValue("any", {}, [ETHERNET]), options)).toEqual({ mode: "any", adapter: {} });
    expect(listenChoiceFor(listenValue("this_computer", {}, [ETHERNET]), options))
      .toEqual({ mode: "this_computer", adapter: {} });
    const value = listenValue("adapter", { name: "Wi-Fi", mac: "f0:57:a6:a8:d4:0f" }, [ETHERNET, WIFI]);
    expect(listenChoiceFor(value, options)).toEqual({
      mode: "adapter", adapter: { name: "Wi-Fi", mac: "F0-57-A6-A8-D4-0F" },
    });
  });

  it("says who can connect in one sentence", () => {
    expect(listenHelp("any", "")).toBe(
      "Touch panels, phones and computers on any network this computer is connected to can open the panel and the Programmer.",
    );
    expect(listenHelp("adapter", "Ethernet")).toBe(
      "Only devices on the Ethernet network, and this computer itself, can open the panel and the Programmer.",
    );
    expect(listenHelp("this_computer", "")).toBe(
      "Only this computer's own screen and browser can open the panel and the Programmer.",
    );
  });

  it("on the appliance, never offers its own screen for the Programmer", () => {
    expect(listenHelp("adapter", "eth0", false)).toBe(
      "Only devices on the eth0 network can open the panel and the Programmer, and this computer's own screen shows the panel.",
    );
    expect(listenHelp("this_computer", "", false)).toBe(
      "Only this computer's own screen shows the panel, and only remote access through OpenAVC Cloud can open the Programmer.",
    );
    expect(ownScreenOpensProgrammer("android_appliance")).toBe(false);
    expect(ownScreenOpensProgrammer("windows_installer")).toBe(true);
  });

  it("compares choices by adapter identity, not spelling", () => {
    expect(sameListenChoice(
      { mode: "adapter", adapter: { name: "Ethernet", mac: "50-EB-F6-D2-FC-29" } },
      { mode: "adapter", adapter: { name: "Ethernet", mac: "50:eb:f6:d2:fc:29" } },
    )).toBe(true);
    expect(sameListenChoice({ mode: "any", adapter: {} }, { mode: "any", adapter: { name: "x" } })).toBe(true);
    expect(sameListenChoice({ mode: "any" }, { mode: "this_computer" })).toBe(false);
  });
});

describe("where the restart dialog waits", () => {
  const preview = { serves_this_address: true, keeps_this_connection: true, panel_addresses: ["10.20.30.5"] };

  it("stays on this page's address when the choice keeps it", () => {
    expect(restartPlan(preview)).toEqual({ cutOff: false, hosts: [""] });
    expect(restartPlan(null)).toEqual({ cutOff: false, hosts: [""] });
  });

  it("moves a browser on this computer to 127.0.0.1", () => {
    expect(restartPlan({ ...preview, serves_this_address: false })).toEqual({ cutOff: false, hosts: ["127.0.0.1"] });
  });

  it("tries the new choice's own addresses from a browser it cuts off", () => {
    expect(restartPlan({ ...preview, serves_this_address: false, keeps_this_connection: false }))
      .toEqual({ cutOff: true, hosts: ["10.20.30.5"] });
    expect(restartPlan({
      serves_this_address: false, keeps_this_connection: false, panel_addresses: [],
    })).toEqual({ cutOff: true, hosts: [] });
  });
});
