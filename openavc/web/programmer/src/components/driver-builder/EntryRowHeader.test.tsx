import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { DriverDefinition } from "../../api/types";
import { ActionsEditor } from "./ActionsEditor";
import { ChildEntityTypesEditor } from "./ChildEntityTypesEditor";
import { CommandBuilder } from "./CommandBuilder";
import { ConfigSchemaEditor } from "./ConfigSchemaEditor";
import { DeviceSettingsEditor } from "./DeviceSettingsEditor";
import type { DriverDraft } from "../../store/driverBuilderStore.helpers";

// Every list in the Driver Builder opens an entry from its row and removes it
// from the same row without opening it.

const draft = {
  id: "acme_widget", name: "Acme Widget", manufacturer: "Acme", category: "utility", version: "1.0.0", transport: "tcp",
  default_config: {},
  config_schema: { unit: { type: "integer", label: "Unit" } },
  state_variables: {}, responses: [], polling: { queries: [] },
  commands: { power_on: { label: "Power On", send: "ON\r", params: {} } },
  actions: [{ id: "open_site", kind: "link", url: "/" }],
  device_settings: { title: { type: "string", label: "Title" } },
  child_entity_types: { zone: { label: "Zone", state_variables: { level: { type: "integer" } } } },
} as unknown as DriverDraft;

const LISTS: [string, React.ComponentType<{ draft: DriverDraft; onUpdate: (p: Partial<DriverDefinition>) => void }>, string, string, string, keyof DriverDefinition][] = [
  ["Commands", CommandBuilder, "power_on", "Power On", "Remove command", "commands"],
  ["Actions", ActionsEditor, "open_site", "link", "Remove action", "actions"],
  ["Config Fields", ConfigSchemaEditor, "unit", "Unit", "Remove config field", "config_schema"],
  ["Device Settings", DeviceSettingsEditor, "title", "Title", "Remove device setting", "device_settings"],
  ["Child Entity Types", ChildEntityTypesEditor, "zone", "Zone · 1 field", "Remove this child type", "child_entity_types"],
];

afterEach(cleanup);

describe.each(LISTS)("a row in %s", (_list, Editor, id, summary, removeLabel, section) => {
  const mount = () => {
    const onUpdate = vi.fn();
    render(<Editor draft={draft} onUpdate={onUpdate} />);
    const remove = screen.getByRole("button", { name: removeLabel });
    const row = remove.parentElement!;
    const isOpen = () => row.nextElementSibling !== null;
    // The child types open on their first entry; every case starts closed.
    if (isOpen()) fireEvent.click(row);
    return { onUpdate, remove, row, isOpen };
  };

  it("shows the id and its summary, and opens and closes", () => {
    const { row, isOpen } = mount();
    expect(row.textContent).toBe(id + summary);
    expect(isOpen()).toBe(false);
    fireEvent.click(row);
    expect(isOpen()).toBe(true);
    fireEvent.click(row);
    expect(isOpen()).toBe(false);
  });

  it("removes the entry without opening it", () => {
    const { remove, onUpdate, isOpen } = mount();
    fireEvent.click(remove);
    expect(onUpdate).toHaveBeenCalledOnce();
    expect(JSON.stringify(onUpdate.mock.calls[0][0][section] ?? {})).not.toContain(id);
    expect(isOpen()).toBe(false);
  });
});
