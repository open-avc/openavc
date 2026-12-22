/** The server's sentence when it cannot read its settings file, so no
 *  password would work; undefined for any other refusal. */
export async function whyNobodyCanSignIn(res: Response): Promise<string | undefined> {
  if (res.status !== 503) return undefined;
  const body = await res.json().catch(() => null);
  return body?.code === "settings_unreadable" ? body.detail : undefined;
}
