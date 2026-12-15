import { describe, it, expect } from "vitest";
import { generateRandomKey } from "./randomKey";

describe("generateRandomKey", () => {
  it("is 32 random bytes written url-safe, with no padding", () => {
    const key = generateRandomKey();
    expect(key).toMatch(/^[A-Za-z0-9_-]{43}$/);
    expect(generateRandomKey()).not.toBe(key);
  });
});
