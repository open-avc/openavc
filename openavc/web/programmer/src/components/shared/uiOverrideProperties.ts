/**
 * What a macro or script can override on a panel element at runtime.
 *
 * Writing `ui.<element id>.<property>` changes that control on every panel
 * showing it, live, and clearing the key puts the element back the way it was
 * authored. The properties are the override table (`openavc/ui/overrides.py`),
 * generated into `api/uiOverrides.gen.ts`; the panel draws the same ones, keyed
 * on the same table. These are the questions the IDE asks of it.
 */
import { UI_OVERRIDE_PROPERTIES, type UiOverrideProperty } from "../../api/uiOverrides.gen";

export { UI_OVERRIDE_PROPERTIES, type UiOverrideProperty };

/** The value type a `ui.<elementId>.<property>` key takes, or undefined for a
 *  key that is not a control override. A picker gives a boolean one Yes / No:
 *  the panel hides a control only on `false`, never on the word "No". */
export function uiOverrideType(key: unknown): UiOverrideProperty["type"] | undefined {
  if (typeof key !== "string" || !key.startsWith("ui.")) return undefined;
  const name = key.slice(key.lastIndexOf(".") + 1);
  return UI_OVERRIDE_PROPERTIES.find((p) => p.name === name)?.type;
}

/** `ui.<elementId>.<property>` for every property, for one element. */
export function uiOverrideKeys(elementId: string): string[] {
  return UI_OVERRIDE_PROPERTIES.map((p) => `ui.${elementId}.${p.name}`);
}

/** The properties the panel reads on an element of `type`. */
export function uiOverridesFor(type: string | undefined): readonly UiOverrideProperty[] {
  return UI_OVERRIDE_PROPERTIES.filter((p) => !p.appliesTo || p.appliesTo.includes(type ?? ""));
}
