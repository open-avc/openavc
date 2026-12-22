/**
 * The box a secret is typed in, as its field's `secretBox` says: one line, or
 * several with their line breaks kept (SecretTextArea). Hidden either way.
 */
import type { ChangeEvent, CSSProperties } from "react";
import { SecretTextArea } from "./SecretTextArea";
import type { SecretBox } from "./secretSetting";

interface Props {
  box: SecretBox;
  value: string;
  onChange: (e: ChangeEvent<HTMLInputElement | HTMLTextAreaElement>) => void;
  id?: string;
  "aria-label"?: string;
  "aria-describedby"?: string;
  "aria-required"?: boolean;
  autoFocus?: boolean;
  disabled?: boolean;
  placeholder?: string;
  style?: CSSProperties;
}

export function SecretInput({ box, style, ...rest }: Props) {
  if (box === "secret-text") return <SecretTextArea {...rest} style={style} />;
  return <input {...rest} type="password" autoComplete="new-password" style={{ width: "100%", ...style }} />;
}
