import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import type { MacroLastRun } from "../../store/logStore";
import { LastRunSummary } from "./LastRunSummary";

const RUN: MacroLastRun = {
  macroId: "system_on", startedAt: 1_000, completedAt: 13_300, duration: 12_300, status: "completed",
  stepErrors: [], conditionalResults: [], groupResults: [], stepSkips: [],
};

const text = (lastRun: MacroLastRun) =>
  render(<LastRunSummary lastRun={lastRun} allMacros={[]} />).container.textContent;

afterEach(cleanup);

describe("LastRunSummary", () => {
  it("says how long the run took and when it ended", () => {
    expect(text(RUN)).toMatch(/Last run: Completed\s*12\.3s at /);
  });

  it("says only when it ended for a run already going when the Programmer connected", () => {
    const said = text({ ...RUN, startedAt: 0, duration: 0 });
    expect(said).toMatch(/Last run: Completed\s*at /);
    expect(said).not.toContain("0.0s");
  });
});
