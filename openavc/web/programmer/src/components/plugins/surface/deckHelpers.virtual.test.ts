import { describe, it, expect } from "vitest";

// A virtual deck runs under its entry's serial cut to letters, digits, - and
// _, so a serial written by hand or by the assistant ("Lobby Deck.1") is the
// deck "LobbyDeck1". Removing that deck, or moving its layout to a real deck,
// takes away the entry that made it.

import { removeVirtualUnit } from "./deckHelpers";

describe("removing a virtual deck", () => {
  it("takes away an entry whose serial the deck runs cut down", () => {
    const config = {
      virtual_decks: [
        { model: "Stream Deck XL", serial: "Lobby Deck.1" },
        { model: "Stream Deck Mini", serial: "Desk_2-b" },
      ],
    };
    expect(removeVirtualUnit(config, "LobbyDeck1").virtual_decks).toEqual([
      { model: "Stream Deck Mini", serial: "Desk_2-b" },
    ]);
  });

  it("takes away every entry that names the same deck", () => {
    const config = {
      virtual_decks: [
        { model: "Stream Deck XL", serial: "A B" },
        { model: "Stream Deck Mini", serial: "AB" },
        { model: "Stream Deck Neo", serial: "C" },
      ],
    };
    expect(removeVirtualUnit(config, "AB").virtual_decks).toEqual([
      { model: "Stream Deck Neo", serial: "C" },
    ]);
  });

  it("keeps entries that are not objects and the rest of the config", () => {
    const config = {
      brightness: 40,
      virtual_decks: ["junk", null, { model: "Stream Deck XL", serial: "VIRT-1" }],
    };
    expect(removeVirtualUnit(config, "VIRT-1")).toEqual({
      brightness: 40,
      virtual_decks: ["junk", null],
    });
  });

  it("leaves a config with no list as it was", () => {
    expect(removeVirtualUnit({ brightness: 40 }, "VIRT-1")).toEqual({ brightness: 40 });
  });
});
