import { describe, it, expect, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";

// A plugin's CONFIG_SCHEMA field, or a group's fields, that is not an
// object: OpenAVC refuses to start such a plugin and its card says which
// field, but its settings form is still drawn. The form passes over that
// field and draws the rest, as the server's readers do.

import { SchemaFormRenderer } from "./PluginConfigForm";
import type { SchemaField } from "../../api/types";

function renderForm(schema: Record<string, unknown>) {
  render(
    <SchemaFormRenderer
      schema={schema as Record<string, SchemaField>}
      values={{}}
      onChange={vi.fn()}
    />,
  );
}

describe("a settings field that is not an object", () => {
  it("is passed over, and the fields around it are drawn", () => {
    renderForm({
      host: { type: "string", label: "Host" },
      port: null,
      mode: "fast",
      advanced: {
        type: "group",
        label: "Advanced",
        fields: { retries: { type: "integer", label: "Retries" }, timeout: 5 },
      },
    });

    expect(screen.getByText("Host")).toBeTruthy();
    expect(screen.getByText("Advanced")).toBeTruthy();
    expect(screen.getByText("Retries")).toBeTruthy();
    expect(document.querySelectorAll("input")).toHaveLength(2);
  });

  it("draws a group whose fields are not an object with nothing in it", () => {
    renderForm({
      host: { type: "string", label: "Host" },
      advanced: { type: "group", label: "Advanced", fields: ["retries"] },
    });

    expect(screen.getByText("Advanced")).toBeTruthy();
    expect(document.querySelectorAll("input")).toHaveLength(1);
  });

  it("draws a list's other columns when one of them is not an object", () => {
    renderForm({
      routes: {
        type: "mapping_list",
        label: "Routes",
        item_schema: { topic: { type: "string", label: "Topic" }, broken: null },
      },
    });

    expect(screen.getByText("Routes")).toBeTruthy();
    expect(screen.getByText("Topic")).toBeTruthy();
  });
});

// A group's values are saved nested under the group's key, where the
// platform reads them (core/plugin_config.py); a group saved as anything else
// holds nothing.
describe("a group saved as something other than an object", () => {
  it("shows its fields empty, and an edit inside it saves a new group", () => {
    const onChange = vi.fn();
    render(
      <SchemaFormRenderer
        schema={{
          connection: {
            type: "group",
            label: "Connection",
            fields: { host: { type: "string", label: "Host" } },
          },
        }}
        values={{ connection: "10.0.0.5" }}
        onChange={onChange}
      />,
    );

    const box = screen.getByRole("textbox") as HTMLInputElement;
    expect(box.value).toBe("");
    fireEvent.change(box, { target: { value: "h" } });
    expect(onChange).toHaveBeenCalledWith("connection", { host: "h" });
  });
});

describe("a login in a group inside a group", () => {
  it("is saved by its whole path", async () => {
    const onSaveLogin = vi.fn(async () => true as boolean | void);
    render(
      <SchemaFormRenderer
        schema={{
          connection: {
            type: "group",
            label: "Connection",
            fields: {
              auth: {
                type: "group",
                label: "Sign-in",
                fields: { password: { type: "string", label: "Password" } },
              },
            },
          },
        } as Record<string, SchemaField>}
        values={{}}
        onChange={vi.fn()}
        onSaveLogin={onSaveLogin}
      />,
    );

    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "pw" } });
    fireEvent.click(screen.getByRole("button", { name: "Save Password" }));
    expect(onSaveLogin).toHaveBeenCalledWith(["connection", "auth", "password"], "pw");
  });
});

// The form draws the config the server answers, which already holds each
// setting's default where the saved config holds no value (as the plugin
// runs with it). A value it is served is drawn as it is: the form keeps no
// default of its own, which would show one where the plugin runs without it
// (a null the integrator saved).
describe("a value the form is served", () => {
  it("is drawn as it is: a choice or a colour with no value shows none, not the schema's default", () => {
    render(
      <SchemaFormRenderer
        schema={{
          mode: {
            type: "select",
            label: "Mode",
            default: "cloud",
            options: [
              { value: "cloud", label: "Cloud" },
              { value: "local", label: "Local" },
            ],
          },
          accent: { type: "color", label: "Accent", default: "#ff0000" },
        } as Record<string, SchemaField>}
        values={{ mode: null, accent: null }}
        onChange={vi.fn()}
      />,
    );

    expect(screen.getByText("Select...")).toBeTruthy();
    expect(screen.queryByText("Cloud")).toBeNull();
    expect(screen.queryByDisplayValue("#ff0000")).toBeNull();
  });
});
