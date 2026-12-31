/**
 * The name written where something of a collection is not connected or not
 * chosen yet (`core/not_connected.py`), and how it is said to a person.
 */
const NOT_HERE = "not_connected_";

export const isNotConnected = (name: unknown): name is string => typeof name === "string" && name.startsWith(NOT_HERE);

/** A command on a device, by their ids. */
export function commandWords(device: string, command: string): string {
  const isWaiting = isNotConnected(device) || isNotConnected(command);
  return isWaiting ? `${saidName(device)} → ${saidName(command)}` : `${device}.${command}`;
}

/** A name, or the key of a status with such a name in it. Any other as it is. */
export function saidName(name: string): string {
  const parts = name.split(".");
  if (!parts.some(isNotConnected)) return name;
  const was = parts.filter((part, i) => i > 0 || part !== "device").map((part) => part.replace(NOT_HERE, "").replace(/_/g, " "));
  return `Not chosen yet (was ${was.join(" ")})`;
}
