import { describe, it, expect, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { coerceCommandParams } from "../../components/shared/commandParams";
import { ActionParamFields, buildParams, seedParamValues } from "./actionParamFields";

// Quick Actions and the setup wizard name a field the way every command form
// does: its label, else its key made readable.
describe("an action's fields", () => {
  it("are named by their label, else their key made readable", () => {
    render(
      <ActionParamFields
        params={{
          level: { type: "integer", label: "Level" },
          input_id: { type: "string", required: true },
          delay_sec: { type: "integer", label: " " },
        }}
        values={{ level: "", input_id: "", delay_sec: "" }}
        onChange={vi.fn()}
      />,
    );
    expect(screen.getByText("Level")).toBeTruthy();
    expect(screen.getByText("Input ID")).toBeTruthy();
    expect(screen.getByText("Delay (sec)")).toBeTruthy();
    expect(screen.queryByText("input_id")).toBeNull();
    expect(screen.getByPlaceholderText("Input ID")).toBeTruthy();
  });

  it("start a parameter named password blank and masked, whatever its definition says", () => {
    const params = {
      password: { type: "string", default: "admin123", label: "Password" },
      level: { type: "integer", default: 5, label: "Level" },
    };
    expect(seedParamValues(params)).toEqual({ password: "", level: "5" });
    render(
      <ActionParamFields params={params} values={{ password: "", level: "5" }} onChange={vi.fn()} />,
    );
    expect((screen.getByPlaceholderText("Password") as HTMLInputElement).type).toBe("password");
  });
});

// An action's button and the Send Command form send the same number for the
// same text: both read it the way the form's check does.
describe("what an action sends", () => {
  const params = {
    count: { type: "integer", label: "Count" },
    gain: { type: "number", label: "Gain" },
    ratio: { type: "float", label: "Ratio" },
  };

  it("sends a number as Send Command does, 1e3 a thousand", () => {
    const typed = { count: "1e3", gain: "2e2", ratio: " 1.5 " };
    expect(buildParams(params, typed)).toEqual({ count: 1000, gain: 200, ratio: 1.5 });
    expect(buildParams(params, typed)).toEqual(coerceCommandParams(params, typed));
  });

  it("leaves out an optional left blank", () => {
    expect(buildParams(params, { count: "", gain: "3", ratio: "" })).toEqual({ gain: 3 });
  });
});
