/** The rule for when two spellings name one model.
 *
 *  Two spellings are one model when their keys are equal: the letters and
 *  digits, in order, whatever the case, the spaces, the punctuation or the
 *  accents, so "DLP 100" and "dlp100" are "DLP-100". A plus sign stays, since
 *  makers sell an "SQ5+" beside an "SQ-5" and they are two products. A name
 *  with no letter or digit has no key, and is no model.
 *
 *  Asked by the Device Audit's "Which driver?" step. The server's copy is
 *  `openavc/utils/model_key.py`, which the audit's report, Discovery and the
 *  community device list ask; both run `tests/fixtures/model_key_cases.json`. */

/** What two spellings of one model share; "" for a name with no letter or
 *  digit. */
export function modelKey(name: string): string {
  const kept = name.toLowerCase().normalize("NFKD").replace(/[^\p{L}\p{N}+]/gu, "");
  return /[^+]/.test(kept) ? kept : "";
}

/** Whether `a` and `b` name one model. A name with no key is no model. */
export function sameModel(a: string, b: string): boolean {
  const key = modelKey(a);
  return key !== "" && key === modelKey(b);
}
