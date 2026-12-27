import { HexColorPicker } from "react-colorful";
import { useAnchoredPanel } from "./AnchoredPanel";
import { colorCodeOf } from "./colorForms";

interface InlineColorPickerProps {
  value: string;
  onChange: (color: string) => void;
  placeholder?: string;
  clearable?: boolean;
  size?: "sm" | "md";
  /** Fill the row it is in and be as tall as the fields around it, as a
   *  command's value boxes are. */
  wide?: boolean;
}

const SIZES = {
  sm: { swatch: 22, box: { width: 72, padding: "3px 4px", fontSize: 11 }, wheel: { width: 160, height: 130 } },
  md: { swatch: 24, box: { width: 80, padding: "4px 6px", fontSize: "var(--font-size-sm)" }, wheel: { width: 180, height: 150 } },
};
const FILLS_ROW = { flex: 1, minWidth: 0 };
/** As tall as the field beside it, whatever that comes to. */
const FIELD_SWATCH = { alignSelf: "stretch", width: 36, borderRadius: "var(--border-radius)" };

/** The color as the swatch and the wheel read it: a device may write one its
 *  own way (255,128,0), and it is drawn as its code. Blank is none. */
const drawable = (written: string) => colorCodeOf(written) ?? written;

export function InlineColorPicker({
  value,
  onChange,
  placeholder,
  clearable = false,
  size = "sm",
  wide = false,
}: InlineColorPickerProps) {
  const drawn = drawable(value || placeholder || "");
  const isInherited = !value && !!placeholder;
  const { swatch, box, wheel } = SIZES[size];
  const swatchShape = wide ? FIELD_SWATCH : { width: swatch, height: swatch, borderRadius: 4 };
  // A box that fills its row keeps the look every other field has.
  const boxShape = wide ? FILLS_ROW : { ...box, borderRadius: 3, border: "1px solid var(--border-color)" };
  // Unlike the list dropdowns this popover is exactly as big as the colour
  // wheel inside it, so it takes no width from the shared panel and is measured
  // instead. `wheel.height` is the wheel's own declared height, which is all the
  // flip-up test needs: a 130px popover should not flip up with 200px below it.
  const panel = useAnchoredPanel<HTMLDivElement, HTMLDivElement>({
    width: "intrinsic",
    wantsHeight: wheel.height,
  });
  const { open } = panel;

  return (
    <div ref={panel.containerRef} style={{ position: "relative", display: "flex", alignItems: "center", gap: 4, ...(wide && FILLS_ROW) }}>
      <div
        ref={panel.triggerRef}
        onClick={panel.toggle}
        style={{
          ...swatchShape, flexShrink: 0,
          backgroundColor: drawn || "transparent",
          border: isInherited ? "1px dashed var(--border-color)" : "1px solid var(--border-color)",
          cursor: "pointer",
          opacity: isInherited ? 0.6 : 1,
        }}
      />
      <input
        value={value}
        onChange={(e) => onChange(e.target.value)}
        placeholder={placeholder || ""}
        style={boxShape}
      />
      {clearable && value && (
        <button
          onClick={() => onChange("")}
          style={{ padding: "2px 4px", fontSize: 10, color: "var(--text-muted)", borderRadius: 3 }}
        >
          Clear
        </button>
      )}
      {open && (
        <div ref={panel.panelRef} style={{
          ...panel.panelStyle,
          background: "var(--bg-elevated)", border: "1px solid var(--border-color)",
          borderRadius: "var(--border-radius)", padding: "var(--space-xs)",
          boxShadow: "var(--shadow-lg)",
        }}>
          <HexColorPicker
            color={drawn || "#000000"}
            onChange={onChange}
            style={wheel}
          />
        </div>
      )}
    </div>
  );
}
