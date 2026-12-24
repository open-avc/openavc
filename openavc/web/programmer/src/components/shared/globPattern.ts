/** Whether a state key, an event or a driver id matches a pattern, as the
 *  platform matches one (`matches` in `openavc/core/pattern_index.py`): `*`
 *  is any run of characters, dots included, `?` any one character, `[ab]` or
 *  `[a-c]` one of those listed and `[!ab]` one that is not. Every other
 *  character is itself, case as written, so a key carrying a regex's special
 *  characters neither throws nor hangs. Both sides run
 *  `tests/fixtures/glob_pattern_cases.json`. No React. */

const GLOB_CHARS = /[*?[]/;

/** Whether the pattern names more than one key. */
export function hasGlobChars(s: string): boolean {
  return GLOB_CHARS.test(s);
}

export function globMatch(pattern: string, key: string): boolean {
  if (!hasGlobChars(pattern)) return pattern === key;
  return globRegExp(pattern).test(key);
}

/** The pattern as an expression matching a whole name. `star` is what a `*`
 *  (or a run of them) is written as: a caller that wants what it stood for
 *  passes a capture group. */
export function globRegExp(pattern: string, star = ".*"): RegExp {
  let source = "";
  let i = 0;
  while (i < pattern.length) {
    const c = pattern[i];
    const end = c === "[" ? closingBracket(pattern, i) : -1;
    if (end > 0) {
      source += oneOf(pattern.slice(i + 1, end));
      i = end;
    } else if (c === "*") {
      if (pattern[i + 1] !== "*") source += star;
    } else {
      source += c === "?" ? "." : literal(c);
    }
    i += 1;
  }
  return new RegExp(`^${source}$`, "su");
}

const literal = (c: string) => c.replace(/[\^$\\.*+?()[\]{}|/]/, "\\$&");

/** Where the bracket opened at `start` closes, or -1 when it never does, and
 *  is a bracket like any other character. A `]` written first is one of the
 *  characters listed. */
function closingBracket(pattern: string, start: number): number {
  const first = start + (pattern[start + 1] === "!" ? 2 : 1);
  return pattern.indexOf("]", first + 1);
}

/** One bracket's characters: a lone one, or a range from one to another (a
 *  range written backwards holds nothing). */
function oneOf(listed: string): string {
  const negated = listed.startsWith("!");
  const chars = [...(negated ? listed.slice(1) : listed)];
  let set = "";
  for (let i = 0; i < chars.length; i += 1) {
    if (chars[i + 1] === "-" && i + 2 < chars.length) {
      if (chars[i] <= chars[i + 2]) set += `${inSet(chars[i])}-${inSet(chars[i + 2])}`;
      i += 2;
    } else {
      set += inSet(chars[i]);
    }
  }
  return `[${negated ? "^" : ""}${set}]`;
}

const inSet = (c: string) => c.replace(/[\^$\\.*+?()[\]{}|/-]/, "\\$&");
