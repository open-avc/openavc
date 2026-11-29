import { describe, expect, it } from "vitest";
import { DRIVER_CATEGORY_IDS } from "../../api/types";
import { CATEGORY_PILLS, expandDriverToCards, rankCards } from "./CommunityBrowser";
import type { CommunityDriver } from "../../api/types";

// The community browser's category filter offers every one of the catalog's
// categories (DRIVER_CATEGORY_IDS), in its order, after All, so a category
// the contract adds gets a pill.

describe("the community browser's category filter", () => {
  it("offers All, then each of the catalog's categories in its order", () => {
    expect(CATEGORY_PILLS.map((p) => p.value)).toEqual(["All", ...DRIVER_CATEGORY_IDS]);
    for (const pill of CATEGORY_PILLS) expect(pill.label.trim()).not.toBe("");
  });

  it("filters by a pill's category", () => {
    const driver = {
      id: "acme_widget",
      name: "Acme Widget",
      manufacturer: "Acme",
      category: "video",
      transport: "tcp",
      version: "1.0.0",
      format: "avcdriver",
      file: "video/acme_widget.avcdriver",
    } as unknown as CommunityDriver;
    const cards = expandDriverToCards(driver);
    expect(rankCards(cards, "", "video")).toHaveLength(1);
    expect(rankCards(cards, "", "audio")).toHaveLength(0);
    expect(rankCards(cards, "", "All")).toHaveLength(1);
  });
});
