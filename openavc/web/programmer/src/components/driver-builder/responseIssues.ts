import type { ValidationIssue } from "./validateDriver";

/** What the platform says about reply rule `index` (POST
 *  /api/driver-definitions/validate), split by where the card shows it.
 *
 *  `pattern` is an issue placed at the rule's match pattern
 *  (`responses[i].match`), shown under the pattern box; `rule` is every other
 *  issue placed at the rule or inside it (`responses[i]`,
 *  `responses[i].then_query`, ...). Whether a pattern is valid is the
 *  platform's call alone (`utils/regex_safety.py`, Python's regular
 *  expressions); the browser's read some patterns differently, so the editor
 *  never judges one itself. */
export function responseRuleIssues(
  issues: readonly ValidationIssue[],
  index: number,
): { pattern: ValidationIssue[]; rule: ValidationIssue[] } {
  const at = `responses[${index}]`;
  const pattern: ValidationIssue[] = [];
  const rule: ValidationIssue[] = [];
  for (const issue of issues) {
    const field = issue.field ?? "";
    if (field === `${at}.match`) pattern.push(issue);
    else if (field === at || field.startsWith(`${at}.`)) rule.push(issue);
  }
  return { pattern, rule };
}
