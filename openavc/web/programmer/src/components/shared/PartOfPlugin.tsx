/**
 * What a driver list says of a driver that came with a plugin: the plugin's
 * name, where an ordinary driver has its Uninstall, and in the Add Device
 * picker beside its manufacturer.
 */
import type { DriverInfo } from "../../api/types";

type Plugin = NonNullable<DriverInfo["plugin"]>;

/** The sentence a driver door answers when asked to change such a driver. */
export function partOfPluginSentence(plugin: Plugin): string {
  return (
    `This driver is part of the ${plugin.name} plugin and cannot be changed or uninstalled ` +
    "on its own. Update or uninstall the plugin instead."
  );
}

/** "Part of the X plugin", in place of a driver's Uninstall; nothing for a
 *  driver that is no plugin's. */
export function PartOfPlugin({ plugin }: { plugin: DriverInfo["plugin"] }) {
  if (!plugin) return null;
  return (
    <span
      title={partOfPluginSentence(plugin)}
      style={{ alignSelf: "center", fontSize: "var(--font-size-sm)", color: "var(--text-muted)" }}
    >
      Part of the {plugin.name} plugin
    </span>
  );
}

/** "X plugin", beside a driver's manufacturer in a picker row; nothing for
 *  a driver that is no plugin's. */
export function PluginTag({ plugin }: { plugin: DriverInfo["plugin"] }) {
  if (!plugin) return null;
  return (
    <span title={partOfPluginSentence(plugin)} style={{ color: "var(--text-muted)", fontSize: 11 }}>
      {plugin.name} plugin
    </span>
  );
}
