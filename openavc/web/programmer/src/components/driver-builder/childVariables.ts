/** A child type's variables as the platform reads them: its declared
 *  `state_variables`, in their order, then each property every child has
 *  that the type does not declare itself (online, label, offline_reason,
 *  offline_detail: CHILD_RESERVED_PROP_SCHEMA in types.gen.ts), a type that
 *  declares one keeping its own. The platform's reading is
 *  `child_variables` in `openavc/drivers/declared_names.py`; both run
 *  `tests/fixtures/child_variables_cases.json`.
 *
 *  A Builder picker of the names a write may set on a child (a command
 *  addressed to one child, a reply rule's child_set or child_list) or a
 *  query may report about one (`queryEntryHelpers.childVariableNames`)
 *  asks this, since the platform accepts each of these there. No React. */

import { CHILD_RESERVED_PROP_SCHEMA } from "../../api/types";

/** One variable's definition: its type, and whatever else it declares. */
export type ChildVariable = { type?: string; [key: string]: unknown };

const isMapping = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** The type's variables, then the properties every child has, a copy of
 *  each that is added. A type or a `state_variables` that is not a mapping
 *  declares nothing. */
export function childVariables(typeDef: unknown): Record<string, ChildVariable> {
  const declared = isMapping(typeDef) ? typeDef.state_variables : undefined;
  const variables: Record<string, ChildVariable> = isMapping(declared)
    ? { ...(declared as Record<string, ChildVariable>) }
    : {};
  for (const [name, decl] of Object.entries(CHILD_RESERVED_PROP_SCHEMA)) {
    if (!Object.prototype.hasOwnProperty.call(variables, name)) variables[name] = { ...decl };
  }
  return variables;
}
