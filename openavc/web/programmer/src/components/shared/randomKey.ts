/**
 * A new random key: 32 random bytes written url-safe, with no padding (43
 * characters). The API key and the Inter-System shared key are both checked
 * by a fast hash, so their strength has to come from their own randomness;
 * this is where both are made.
 */
export function generateRandomKey(): string {
  const raw = new Uint8Array(32);
  crypto.getRandomValues(raw);
  return btoa(String.fromCharCode(...raw))
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}
