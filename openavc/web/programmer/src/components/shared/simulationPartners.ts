/** Which devices the start dialog ticks together: an IR device and the
 *  bridge it sends through, as the server names them (the simulation
 *  status's `simulated_with`, IR device id to bridge id). The server chooses
 *  them together again when simulation starts, so the dialog only shows it. */

export type Partners = Record<string, string>;

/** The devices ticked or unticked with `id`: its bridge and every IR device
 *  on that bridge, or `id` alone. */
export function chosenWith(id: string, partners: Partners): string[] {
  const bridge = partners[id] ?? id;
  const onIt = Object.keys(partners).filter((d) => partners[d] === bridge);
  return onIt.length ? [bridge, ...onIt] : [id];
}

/** `selected` (null: every id in `all`) with each of `ids` ticked or unticked. */
export function toggled(selected: Set<string> | null, all: string[], ids: string[], checked: boolean): Set<string> {
  const next = new Set(selected ?? all);
  for (const id of ids) {
    if (checked) next.add(id);
    else next.delete(id);
  }
  return next;
}

/** The line under a device that is simulated with another, or "". Devices
 *  are named as `devices` names them. */
export function partnerLine(id: string, partners: Partners, devices: { id: string; name?: string }[]): string {
  const nameOf = (other: string) => devices.find((d) => d.id === other)?.name || other;
  const bridge = partners[id];
  if (bridge) return `Sends through ${nameOf(bridge)}; simulated with it`;
  const onIt = Object.keys(partners).filter((d) => partners[d] === id);
  if (onIt.length) return `Simulated with its IR devices: ${onIt.map(nameOf).join(", ")}`;
  return "";
}
