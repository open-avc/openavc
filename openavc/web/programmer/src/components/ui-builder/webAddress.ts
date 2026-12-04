/**
 * Which addresses a Web Page element shows, as the Builder's URL field says it.
 *
 * MIRRORS `addressRefusal` in openavc/web/panel/modules/web.js, where the rule
 * is explained and enforced: the panel refuses an address wherever it came
 * from (the element, a state key, a `ui.<id>.url` override), and this copy
 * says so at the field before a panel has to. Both run
 * tests/fixtures/web_address_cases.json.
 */

/** Why an address is not shown: nothing to show, not an http(s) address with
 *  a host, or the OpenAVC system's own address. */
export type AddressRefusal = "none" | "not_web" | "own";

/** A name a computer has for itself. */
function isOwnComputer(hostname: string): boolean {
  const name = hostname.replace(/^\[|\]$/g, "").toLowerCase();
  return name === "localhost" || name.endsWith(".localhost")
    || /^127\./.test(name) || name === "0.0.0.0"
    || name === "::1" || name === "::" || /^::ffff:7f/.test(name);
}

/** The port an address is reached on, written or not. */
function portOf(parsed: URL): string {
  if (parsed.port) return parsed.port;
  return parsed.protocol === "https:" ? "443" : "80";
}

/** `text` read as an address, or null for text that is not one. */
function parsedOrNull(text: string): URL | null {
  try {
    return new URL(text);
  } catch {
    return null;
  }
}

/** `text` as an http or https address with a host, or null for anything else. */
function webAddress(text: string): URL | null {
  const parsed = parsedOrNull(text);
  if (!parsed?.hostname) return null;
  return ["http:", "https:"].includes(parsed.protocol) ? parsed : null;
}

/** Whether `parsed` is an address of the system a panel open at `page` is
 *  on: the same port, at the same name or at another of a computer's names
 *  for itself. */
/** Whether `text` lands on another address where the panel reads it, against
 *  `page`, than read alone: an address written relative to the panel's own
 *  (`http:/programmer` on an http panel), which is the panel's own address. */
function readsAsPanels(text: string, parsed: URL, page: URL): boolean {
  try {
    return new URL(text, page).href !== parsed.href;
  } catch {
    return true;
  }
}

function isOwnAddress(parsed: URL, page: URL): boolean {
  if (portOf(parsed) !== portOf(page)) return false;
  if (parsed.hostname === page.hostname) return true;
  return isOwnComputer(parsed.hostname) && isOwnComputer(page.hostname);
}

/**
 * Why `address` is not shown by a panel open at `pageAddress`, or null for
 * one that is.
 */
export function addressRefusal(address: unknown, pageAddress: string): AddressRefusal | null {
  const text = typeof address === "string" ? address.trim() : "";
  if (!text) return "none";
  const parsed = webAddress(text);
  if (!parsed) return "not_web";
  const page = parsedOrNull(pageAddress);
  if (!page) return null;
  return isOwnAddress(parsed, page) || readsAsPanels(text, parsed, page) ? "own" : null;
}

/** What the URL field says under an address that will not be shown. An empty
 *  field says nothing: the page review names an element with no URL. */
export const ADDRESS_REFUSAL_WORDS: Record<Exclude<AddressRefusal, "none">, string> = {
  not_web: "A Web Page URL starts with http:// or https://.",
  own: "This is the OpenAVC system's own address, which a Web Page element does not show.",
};
