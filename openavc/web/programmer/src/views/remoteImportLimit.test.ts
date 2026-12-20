import { describe, expect, it } from "vitest";
import { REMOTE_ACCESS_UPLOAD_BYTES, remoteImportRefusal } from "./remoteImportLimit";

describe("importing through Remote Access", () => {
  it("refuses a file over the limit before it is sent, naming the file and where to import it", () => {
    const refusal = remoteImportRefusal({ name: "lobby.zip", size: 48_200_000 }, true);

    expect(refusal).toBe(
      "lobby.zip is 48 MB. Files over 12 MB can't be imported through Remote Access. " +
        "Import it from a computer on the system's own network.",
    );
  });

  it("takes a file at the limit", () => {
    expect(remoteImportRefusal({ name: "lobby.zip", size: REMOTE_ACCESS_UPLOAD_BYTES }, true)).toBeNull();
  });

  it("takes any size on the system's own network", () => {
    expect(remoteImportRefusal({ name: "lobby.zip", size: 3_000_000_000 }, false)).toBeNull();
  });
});
