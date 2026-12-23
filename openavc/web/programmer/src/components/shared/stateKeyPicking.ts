/**
 * How a key is picked in the state picker (VariableKeyPicker): with Enter, by
 * making a new variable, or not at all when the picker took the place of a
 * value box somebody typed "$" in.
 */
import { useRef } from "react";
import type { VariableConfig } from "../../api/types";

/** The key Enter picks from what the search found: the one typed in full, or
 *  the only one left. */
export function keyForEnter(text: string, found: { key: string }[]): string | undefined {
  if (found.some((entry) => entry.key === text)) return text;
  return text && found.length === 1 ? found[0].key : undefined;
}

interface NewVariable {
  id: string;
  type: string;
  typedDefault: string;
  label: string;
}

function defaultFrom({ type, typedDefault }: NewVariable): unknown {
  if (type === "boolean") return typedDefault === "true";
  return type === "number" ? Number(typedDefault) || 0 : typedDefault;
}

/** The variable the create form describes, its default in the type's own form. */
export function variableFrom(form: NewVariable): VariableConfig {
  return { id: form.id, type: form.type, default: defaultFrom(form), label: form.label.trim() || form.id };
}

/** For a picker drawn in place of the box being typed in: it opens at once,
 *  and `onGiveUp` is told when it closes with nothing picked. */
export function useInPlaceOfBox(value: string, onGiveUp: (() => void) | undefined) {
  const wasPicked = useRef(false);
  return {
    openAtFirst: onGiveUp !== undefined && !value,
    picked: () => { wasPicked.current = true; },
    closed: () => {
      if (!wasPicked.current && !value) onGiveUp?.();
      wasPicked.current = false;
    },
  };
}
