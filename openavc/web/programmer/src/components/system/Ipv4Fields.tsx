import type { Ipv4Form } from "./ipv4Form";
import { fieldRow, inputStyle, labelStyle } from "./settingsStyles";

const STATIC_FIELDS = [
  { field: "address", label: "Address", placeholder: "192.168.1.50/24" },
  { field: "gateway", label: "Gateway", placeholder: "192.168.1.1" },
  { field: "dns", label: "DNS servers", placeholder: "8.8.8.8, 1.1.1.1" },
] as const;

/** Automatic or static, and the static address's own fields. */
export function Ipv4Fields({ form, onChange }: {
  form: Ipv4Form;
  onChange: (edit: Partial<Ipv4Form>) => void;
}) {
  return (
    <>
      <div style={fieldRow}>
        <label style={labelStyle}>Address mode</label>
        <select
          style={{ ...inputStyle, cursor: "pointer" }}
          value={form.method}
          onChange={(e) => onChange({ method: e.target.value as Ipv4Form["method"] })}
        >
          <option value="auto">Automatic (DHCP)</option>
          <option value="manual">Static IP</option>
        </select>
      </div>
      {form.method === "manual" && STATIC_FIELDS.map(({ field, label, placeholder }) => (
        <div key={field} style={fieldRow}>
          <label style={labelStyle}>{label}</label>
          <input
            style={inputStyle}
            value={form[field]}
            placeholder={placeholder}
            onChange={(e) => onChange({ [field]: e.target.value })}
          />
        </div>
      ))}
    </>
  );
}
