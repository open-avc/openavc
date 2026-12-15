import { isSecretSetting } from "../shared/secretSetting";

type Definition = Record<string, unknown>;

/** The commands a group step offers: those every member's driver declares,
 *  each as the first member declares it, except that a parameter any member
 *  marks secret is drawn as one. The save keeps such a value on this system
 *  whichever member marks it, so the box is the same whatever order the
 *  group lists its members in (the step's lint names a member that is not
 *  sent the saved value). */
export function sharedGroupCommands(commandSets: Record<string, unknown>[]): Record<string, Definition> {
  if (commandSets.length === 0) return {};
  const shared: Record<string, Definition> = {};
  for (const [command, definition] of Object.entries(commandSets[0])) {
    if (commandSets.every((set) => command in set)) {
      shared[command] = withSecretsFromAnyMember(command, asDefinition(definition), commandSets);
    }
  }
  return shared;
}

function asDefinition(value: unknown): Definition {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? (value as Definition) : {};
}

function paramsOf(definition: Definition): Definition {
  return asDefinition(definition.params);
}

function withSecretsFromAnyMember(
  command: string,
  definition: Definition,
  commandSets: Record<string, unknown>[],
): Definition {
  const params = paramsOf(definition);
  const secret = Object.keys(params).filter(
    (key) =>
      !isSecretSetting(key, params[key]) &&
      commandSets.some((set) => isSecretSetting(key, paramsOf(asDefinition(set[command]))[key])),
  );
  if (secret.length === 0) return definition;
  const merged: Definition = { ...params };
  for (const key of secret) merged[key] = { ...asDefinition(params[key]), secret: true };
  return { ...definition, params: merged };
}
