/**
 * The box a secret of more than one line is typed or pasted in: a client key,
 * a certificate. A password input holds one line and drops the line breaks of
 * what is pasted, so the driver received a different value.
 *
 * Hidden as a password input hides its text: every character is drawn as a
 * dot, it cannot be copied, cut or dragged out, and no spelling check or
 * password manager reads it. Which field takes it is `secretBox`
 * (secretSetting.ts).
 */
import type { CSSProperties, SyntheticEvent, TextareaHTMLAttributes } from "react";
import { PASSWORD_MANAGER_IGNORE } from "./passwordManagers";

const TEXT_SECURITY = "-webkit-text-security";

/** Drawn as dots, or not drawn at all by a browser that has no dots to draw. */
function hidden(): CSSProperties {
  const dots = typeof CSS !== "undefined" && CSS.supports?.(TEXT_SECURITY, "disc");
  return dots
    ? ({ WebkitTextSecurity: "disc" } as CSSProperties)
    : { color: "transparent", caretColor: "var(--text-primary)" };
}

const keepIn = (e: SyntheticEvent) => e.preventDefault();

type Props = Omit<
  TextareaHTMLAttributes<HTMLTextAreaElement>,
  "value" | "autoComplete" | "spellCheck" | "onCopy" | "onCut" | "onDragStart"
> & { value: string };

export function SecretTextArea({ value, style, rows = 4, ...rest }: Props) {
  return (
    <textarea
      {...rest}
      {...PASSWORD_MANAGER_IGNORE}
      value={value}
      rows={rows}
      autoComplete="off"
      autoCorrect="off"
      autoCapitalize="none"
      spellCheck={false}
      onCopy={keepIn}
      onCut={keepIn}
      onDragStart={keepIn}
      // An empty box shows its placeholder, which is not hidden.
      style={{ width: "100%", resize: "vertical", ...style, ...(value === "" ? {} : hidden()) }}
    />
  );
}
