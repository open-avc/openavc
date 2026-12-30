/**
 * A Color Picker's fields: what it sets the color of, the parts it draws, the
 * shape of its color area, the colors its swatches pick, and how a drag sends.
 *
 * The parts shown as ticked are the ones the panel draws (`pickerParts`), and
 * the last of the color area and the swatches cannot be turned off: a picker
 * with neither has nothing to choose with.
 */
import { ArrowDown, ArrowUp, Plus, X } from "lucide-react";
import type { ReactNode } from "react";
import { COLOR_PICKER, PROJECT_VALUES } from "../../../api/projectValues.gen";
import { InlineColorPicker } from "../../shared/InlineColorPicker";
import { connectedLight, runsDimmer, turnBrightness } from "../colorLights";
import { pickerParts, swatchesOf } from "../colorPickerLayout";
import { BrightnessNote, ColorLightSection, useColorLights } from "./ColorLightSection";
import { FieldHint, FieldRow, SubSection, type FieldProps } from "./FieldRow";
import { useRowKeys } from "./rowKeys";
import { DimmerRangeRows, SendRows } from "./ValueFields";

const SHAPES = PROJECT_VALUES.UIElement.picker_shape;
const SHAPE_WORDS: Record<(typeof SHAPES.words)[number], string> = { wheel: "Wheel", rectangle: "Rectangle" };

export function ColorPickerFields({ element, onChange }: FieldProps) {
  const parts = pickerParts(element);
  const swatchesOn = element.show_swatches !== false;
  const found = useColorLights();
  const light = found ? connectedLight(element, found.lights) : undefined;
  return (
    <>
      {found && <ColorLightSection element={element} found={found} onChange={onChange} />}
      <FieldRow label="Show">
        <div style={{ display: "flex", flexDirection: "column", gap: 4 }}>
          <Part on={parts.area} fixed={!parts.swatches} set={(on) => onChange({ show_color_area: on })}>Color area</Part>
          <Part on={parts.brightness} set={(on) => onChange(turnBrightness(on, element, light))}>Brightness</Part>
          <Part on={swatchesOn} fixed={swatchesOn && element.show_color_area === false} set={(on) => onChange({ show_swatches: on })}>
            Swatches
          </Part>
        </div>
      </FieldRow>
      {found && <FieldHint><BrightnessNote element={element} light={light} onChange={onChange} /></FieldHint>}
      {runsDimmer(element) && <DimmerRangeRows element={element} onChange={onChange} />}
      {parts.area && (
        <FieldRow label="Shape">
          <select
            value={SHAPES.words.find((word) => word === element.picker_shape) ?? SHAPES.otherwise}
            onChange={(e) => onChange({ picker_shape: e.target.value })}
            style={{ flex: 1 }}
          >
            {SHAPES.words.map((word) => <option key={word} value={word}>{SHAPE_WORDS[word]}</option>)}
          </select>
        </FieldRow>
      )}
      {swatchesOn && (
        <SwatchList
          key={element.id}
          swatches={swatchesOf(element)}
          onChange={(swatches) => onChange({ swatches })}
        />
      )}
      <SubSection label="Send" />
      <SendRows element={element} onChange={onChange} rate="100" />
    </>
  );
}

/** One part's tick box. `fixed` is a part that cannot be turned off just now. */
function Part({ on, fixed = false, set, children }: {
  on: boolean;
  fixed?: boolean;
  set: (on: boolean) => void;
  children: ReactNode;
}) {
  return (
    <label
      title={fixed ? "Keep the color area or the swatches on" : undefined}
      style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11, cursor: fixed ? "default" : "pointer", opacity: fixed ? 0.6 : 1 }}
    >
      <input type="checkbox" checked={on} disabled={fixed} onChange={(e) => set(e.target.checked)} />
      {children}
    </label>
  );
}

/** The color a new swatch starts as: the first of the usual ones not there yet. */
function nextSwatch(swatches: readonly string[]): string {
  const there = new Set(swatches.map((color) => color.toLowerCase()));
  return COLOR_PICKER.default_swatches.find((color) => !there.has(color)) ?? "#ffffff";
}

function SwatchList({ swatches, onChange }: {
  swatches: readonly string[];
  onChange: (swatches: string[]) => void;
}) {
  const rows = useRowKeys(swatches.length);
  const full = swatches.length >= COLOR_PICKER.most_swatches;

  const swap = (i: number, j: number) => {
    rows.swap(i, j);
    onChange(swatches.map((color, at) => (at === i ? swatches[j] : at === j ? swatches[i] : color)));
  };
  const remove = (index: number) => {
    rows.removeAt(index);
    onChange(swatches.filter((_, at) => at !== index));
  };

  return (
    <>
      <SubSection label="Swatches" />
      {swatches.map((color, i) => (
        <div key={rows.keys[i]} role="group" aria-label={`Swatch ${i + 1}`} style={{ display: "flex", alignItems: "center", gap: 2 }}>
          <InlineColorPicker
            value={color}
            onChange={(picked) => onChange(swatches.map((was, at) => (at === i ? picked : was)))}
          />
          <RowButton title="Move up" disabled={i === 0} onClick={() => swap(i, i - 1)}><ArrowUp size={12} /></RowButton>
          <RowButton title="Move down" disabled={i === swatches.length - 1} onClick={() => swap(i, i + 1)}><ArrowDown size={12} /></RowButton>
          <RowButton title="Remove swatch" onClick={() => remove(i)}><X size={12} /></RowButton>
        </div>
      ))}
      <button
        type="button"
        disabled={full}
        title={full ? `A Color Picker holds up to ${COLOR_PICKER.most_swatches} swatches` : undefined}
        onClick={() => onChange([...swatches, nextSwatch(swatches)])}
        style={{ display: "flex", alignItems: "center", gap: 2, alignSelf: "flex-start", padding: "2px 6px", fontSize: 11, color: "var(--accent)", opacity: full ? 0.5 : 1 }}
      >
        <Plus size={12} /> Add Swatch
      </button>
    </>
  );
}

function RowButton({ title, disabled = false, onClick, children }: {
  title: string;
  disabled?: boolean;
  onClick: () => void;
  children: ReactNode;
}) {
  return (
    <button
      type="button"
      title={title}
      disabled={disabled}
      onClick={onClick}
      style={{ display: "flex", padding: 3, color: "var(--text-muted)", opacity: disabled ? 0.3 : 1 }}
    >
      {children}
    </button>
  );
}
