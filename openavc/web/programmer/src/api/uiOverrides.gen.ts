// GENERATED FILE - DO NOT EDIT.
// Rendered from the override table (openavc/ui/overrides.py).
// Regenerate with:  python -m openavc.ui.overrides_gen
// A test compares this file against a fresh render, so hand edits fail CI.
//
// Each property a `ui.<element id>.<property>` key changes on a panel control,
// in the order the IDE offers them.

/** One property a `ui.<element id>.<property>` key changes on a panel control. */
export interface UiOverrideProperty {
  /** The key suffix: `ui.<element id>.<name>`. */
  readonly name: string;
  /** What the author picks it by. */
  readonly label: string;
  /** The kind of value it takes, shown as the row's type badge. */
  readonly type: "string" | "boolean" | "number";
  readonly hint: string;
  /** The element types the panel reads it on, when that is not every type. A
   *  picker offers the key on those alone. */
  readonly appliesTo?: readonly string[];
}

export const UI_OVERRIDE_PROPERTIES: readonly UiOverrideProperty[] = [
  {
    "name": "label",
    "label": "Label",
    "type": "string",
    "hint": "The words on the control, or its caption, replacing the ones it was given."
  },
  {
    "name": "visible",
    "label": "Visible",
    "type": "boolean",
    "hint": "Show or hide the control. No hides it."
  },
  {
    "name": "bg_color",
    "label": "Background color",
    "type": "string",
    "hint": "A CSS color, e.g. #e67e22."
  },
  {
    "name": "text_color",
    "label": "Text color",
    "type": "string",
    "hint": "A CSS color, e.g. #ffffff."
  },
  {
    "name": "opacity",
    "label": "Opacity",
    "type": "number",
    "hint": "0 to 1. Below 1 fades the control."
  },
  {
    "name": "url",
    "label": "URL",
    "type": "string",
    "hint": "The page a Web Page element shows, in place of its own URL. Clearing the key puts that one back.",
    "appliesTo": [
      "web"
    ]
  }
];
