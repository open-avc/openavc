// Whether a setting holds a secret: the one rule every form asks before it
// shows, pre-fills, trims or number-reads a value.
//
// A secret is the connection `password`, whatever its definition says, or any
// field whose definition says `secret: true` (a config field, a command or
// action parameter, a device setting) or `type: password`, an older spelling
// of `secret: true` that drivers still carry. `secret` counts only when it is
// a real `true`. `key` is the field's name, or null where only the definition
// is at hand.
//
// Mirrors is_secret_setting in openavc/drivers/spec.py, which the server's
// readers ask (the logs, reports, the login file, the space trimming, the
// driver validator, and drivers/secret_params for a command's parameters);
// tests/test_secret_setting_parity.py runs one corpus through both. Every
// caller passes the field's key whenever it has one, so a field named
// `password` reads the same everywhere; that test also fails a call that
// passes `null` for it.

export const PASSWORD_FIELD = "password";

export function isSecretSetting(key: string | null | undefined, def: unknown): boolean {
  if (key === PASSWORD_FIELD) return true;
  if (def === null || typeof def !== "object" || Array.isArray(def)) return false;
  const d = def as { secret?: unknown; type?: unknown };
  return d.secret === true || d.type === "password";
}

/** The box a secret declared as `def` is typed in: `secret-text`
 *  (SecretTextArea) for a multi-line `text` field, whose line breaks are part
 *  of the value and which a password input would drop, else `password`. */
export type SecretBox = "password" | "secret-text";

export function secretBox(def: unknown): SecretBox {
  return (def as { type?: unknown } | null | undefined)?.type === "text" ? "secret-text" : "password";
}

/** Whether a form's widget for a field is one a secret is typed in. */
export function isSecretBox(kind: string): kind is SecretBox {
  return kind === "password" || kind === "secret-text";
}

/** The type of the plain input a form shows the value of field `key`
 *  (declared as `def`) in: masked for a secret, else `otherwise`. */
export function maskedInputType(
  key: string | null | undefined,
  def: unknown,
  otherwise: string,
): string {
  return isSecretSetting(key, def) ? "password" : otherwise;
}
