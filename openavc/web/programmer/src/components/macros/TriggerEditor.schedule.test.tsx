import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen, fireEvent } from "@testing-library/react";

// The schedule editor's preset, time, day buttons and field editor each
// rebuild the cron they show. On a cron they cannot read they used to rewrite
// it: a first-of-the-month schedule opened as "Every day at...", and a change
// of time made it run every day; a day button on "mon-fri" kept only the day
// pressed. They now offer themselves only for a cron they rebuild as it was.

import { ScheduleEditor } from "./TriggerEditor";
import { useConnectionStore } from "../../store/connectionStore";
import type { TriggerConfig } from "../../api/types";

beforeEach(() => {
  useConnectionStore.setState({ connected: true, liveState: {} });
});

function open(cron: string) {
  const onChange = vi.fn();
  const trigger = { id: "t1", type: "schedule", cron } as TriggerConfig;
  render(<ScheduleEditor trigger={trigger} onChange={onChange} />);
  return onChange;
}

describe("the schedule's preset", () => {
  it.each(["0 9 1 * *", "0 0 * 1 *", "*/15 8-17 * * 1-5", "30 8-17 * * *", "0 8 * * 1#1", "@daily"])(
    "opens %j on Custom, with no time to change",
    (cron) => {
      open(cron);
      expect(screen.getByDisplayValue("Custom")).toBeTruthy();
      expect(screen.queryByText("Time")).toBeNull();
    },
  );

  it.each([
    ["30 7 * * *", "Every day at..."],
    ["0 18 * * 1-5", "Weekdays at..."],
    ["15 12 * * 0,6", "Weekends at..."],
    ["0 * * * *", "Every hour"],
  ])("opens %j on its preset", (cron, label) => {
    open(cron);
    expect(screen.getByDisplayValue(label)).toBeTruthy();
  });

  it("moves to Custom when the raw expression is typed into something no preset makes", () => {
    open("30 7 * * *");
    fireEvent.click(screen.getByText(/Raw cron expression/));
    fireEvent.change(screen.getByDisplayValue("30 7 * * *"), { target: { value: "0 9 1 * *" } });
    expect(screen.getByDisplayValue("Custom")).toBeTruthy();
    expect(screen.queryByText("Time")).toBeNull();
  });

  it("changes only the time of a preset's cron", () => {
    const onChange = open("0 18 * * 1-5");
    fireEvent.change(screen.getByDisplayValue("18"), { target: { value: "19" } });
    expect(onChange).toHaveBeenLastCalledWith({ cron: "0 19 * * 1-5" });
  });
});

describe("the day buttons", () => {
  it.each(["0 8 * * mon-fri", "0 8 * * 1#1", "0 8 * * 1-5/2", "0 9 1 * *", "0 8 * * * 0", "@daily"])(
    "are not offered for %j",
    (cron) => {
      open(cron);
      expect(screen.queryByRole("button", { name: "Mon" })).toBeNull();
    },
  );

  it("add a day to the days written out", () => {
    const onChange = open("0 18 * * 1-5");
    fireEvent.click(screen.getByRole("button", { name: "Sat" }));
    expect(onChange).toHaveBeenLastCalledWith({ cron: "0 18 * * 1,2,3,4,5,6" });
  });

  it("read 7 as Sunday", () => {
    const onChange = open("0 18 * * 1,7");
    fireEvent.click(screen.getByRole("button", { name: "Sun" }));
    expect(onChange).toHaveBeenLastCalledWith({ cron: "0 18 * * 1" });
  });
});

describe("the field-by-field editor", () => {
  it.each(["@daily", "0 8 * * * 0"])("shows no five fields for %j", (cron) => {
    open(cron);
    fireEvent.click(screen.getByText(/Field-by-field editor/));
    expect(screen.queryByText("Minute")).toBeNull();
    expect(screen.getByText(/Edit this schedule in the raw cron expression/)).toBeTruthy();
  });

  it("edits one field of a five-field cron", () => {
    const onChange = open("0 8 * * 1-5");
    fireEvent.click(screen.getByText(/Field-by-field editor/));
    fireEvent.change(screen.getByDisplayValue("1-5"), { target: { value: "1-6" } });
    expect(onChange).toHaveBeenLastCalledWith({ cron: "0 8 * * 1-6" });
  });
});
