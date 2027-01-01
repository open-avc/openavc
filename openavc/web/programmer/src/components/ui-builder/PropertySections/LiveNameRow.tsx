/**
 * The Live name row under a control's own words, and the picker it and each row
 * of a Dropdown or List choose a name with.
 */
import { useState } from "react";
import { Tag } from "lucide-react";
import type { NameChoice } from "../../../api/liveNames";
import { HONORED_SHOW_SLOTS } from "../../../api/uiBindingReach.gen";
import type { ProjectConfig } from "../../../api/types";
import { SearchableSelect, type SelectGroup } from "../../shared/SearchableSelect";
import { VariableKeyPicker } from "../../shared/VariableKeyPicker";
import { liveNameKey } from "../liveName";
import { withShowSlot } from "./bindingSlots";
import { FieldHint, FieldRow, type FieldProps } from "./FieldRow";
import { notTheOne, useNameChoices } from "./useNameChoices";

/** The choice that opens every other value there is. No state key has a space. */
const ANOTHER = "another value";
const ICON = { face: <Tag size={12} />, title: "Live name" };

/** Whether the panel puts a live name on this type of control. */
export function takesLiveName(type: string): boolean {
  return Object.prototype.hasOwnProperty.call(HONORED_SHOW_SLOTS, type) && HONORED_SHOW_SLOTS[type].includes("label");
}

/** What a live name is called in the editor: the child entity it is of, a variable, or the key itself. */
export function nameWords(key: string, chosen: NameChoice | null | undefined, project: ProjectConfig): string {
  if (!key) return "";
  const variable = (project.variables ?? []).find(({ id }) => key === `var.${id}`);
  return chosen?.words ?? variable?.label ?? key;
}

/** Each device's names, in a group of their own. */
function byDevice(every: NameChoice[]): SelectGroup[] {
  const groups = new Map<string, SelectGroup>();
  for (const { key, words, device } of every) {
    const id = key.split(".")[1];
    if (!groups.has(id)) groups.set(id, { label: device, options: [] });
    groups.get(id)!.options.push({ value: key, label: words });
  }
  return [...groups.values()];
}

/** What the list holds under "off": one it has that is not among the rest, what
 *  the control is about or, while that is nothing, every device's names. */
function nameGroups(value: string, words: string, offered: NameChoice[], every: NameChoice[]): SelectGroup[] {
  const others = offered.length > 0 ? [] : every;
  const severalDevices = new Set(offered.map((one) => one.device)).size > 1;
  const own = offered.map((one) => ({ value: one.key, label: one.words, meta: severalDevices ? one.device : undefined }));
  const isOther = value !== "" && ![...offered, ...others].some((one) => one.key === value);
  return [
    ...(isOther ? [{ options: [{ value, label: words }] }] : []),
    ...(own.length > 0 ? [{ label: "This control", options: own }] : []),
    { options: [{ value: ANOTHER, label: "Another value\u2026" }] },
    ...byDevice(others),
  ];
}

/** Choose a live name: none, one of those the control is about, or any other value. */
export function LiveNamePicker({ value, words, offered, every, off, onChange, inRow = false }: {
  value: string;
  /** What the one chosen is called. */
  words: string;
  offered: NameChoice[];
  /** What there is to choose from while the control is about nothing yet. */
  every: NameChoice[];
  /** What it says for none. */
  off: string;
  onChange: (key: string) => void;
  /** Opened by an icon, for a row with no room for the name itself. */
  inRow?: boolean;
}) {
  const [another, setAnother] = useState(false);
  if (another) {
    return (
      <VariableKeyPicker
        value=""
        onChange={(key) => { setAnother(false); onChange(key); }}
        onGiveUp={() => setAnother(false)}
        style={{ flex: 1 }}
      />
    );
  }
  return (
    <SearchableSelect
      value={value}
      onChange={(key) => (key === ANOTHER ? setAnother(true) : onChange(key))}
      groups={nameGroups(value, words, offered, every)}
      placeholder={off}
      searchPlaceholder="Search names..."
      icon={inRow ? ICON : undefined}
      style={inRow ? undefined : { flex: 1, minWidth: 0 }}
      testId="live-name"
    />
  );
}

/** A control's live name, under the words that stand for it. */
export function LiveNameRow({ element, project, onChange, words }: FieldProps & {
  project: ProjectConfig;
  /** What the editor calls the control's own words. */
  words: "label" | "text";
}) {
  const { choices, every, chosen } = useNameChoices(element);
  const key = liveNameKey(element);
  const instead = notTheOne(key, choices);
  return (
    <>
      <FieldRow label="Live name">
        <LiveNamePicker
          value={key}
          words={nameWords(key, chosen[key], project)}
          offered={choices}
          every={every}
          off="Off"
          onChange={(next) => onChange({ bindings: withShowSlot(element, "label", next ? { source: "state", key: next } : undefined) })}
        />
      </FieldRow>
      {key && (
        <FieldHint>
          {chosen[key]
            ? `The name in ${chosen[key].device}. The ${words} is shown until it has one.`
            : `The ${words} is shown while this is empty.`}
        </FieldHint>
      )}
      {instead && <FieldHint tone="warning">{`This control uses ${instead.words}.`}</FieldHint>}
    </>
  );
}
