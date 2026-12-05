/**
 * What a plugin declares it does, in the words the server's capability table
 * gives each capability (`GET /api/plugins/capability-words`). Browse's cards
 * and an installed plugin's details both list them; the Programmer keeps no
 * words of its own. A capability the server has no words for shows by name.
 */
import { useEffect } from "react";
import { usePluginStore } from "../../store/pluginStore";
import type { CapabilityWords } from "../../api/restClient";

/** The declared capabilities with their words: the table's order first, then
 *  any the table does not know, by name, in the order declared. */
export function wordsFor(
  declared: readonly string[],
  table: readonly CapabilityWords[],
): CapabilityWords[] {
  const wanted = new Set(declared);
  const known = table.filter((c) => wanted.has(c.name));
  const named = new Set(table.map((c) => c.name));
  const unknown = [...wanted].filter((name) => !named.has(name));
  return [...known, ...unknown.map((name) => ({ name, words: name }))];
}

/** The words of each capability in `capabilities`, one per line, the
 *  capability's own name on hover. */
export function CapabilityWordsList({ capabilities }: { capabilities: readonly string[] }) {
  const table = usePluginStore((s) => s.capabilityWords);
  const load = usePluginStore((s) => s.loadCapabilityWords);
  useEffect(() => {
    void load();
  }, [load]);
  return (
    <ul
      style={{
        margin: "var(--space-xs) 0 0",
        paddingLeft: "var(--space-lg)",
        fontSize: 11,
        lineHeight: 1.5,
        color: "var(--text-secondary)",
      }}
    >
      {wordsFor(capabilities, table).map((c) => (
        <li key={c.name} title={c.name}>
          {c.words}
        </li>
      ))}
    </ul>
  );
}

/** A Browse card's note before Install: a plugin runs as code on this
 *  server, and what this one declares it does. */
export function RunsAsCode({ capabilities = [] }: { capabilities?: readonly string[] }) {
  const declares = capabilities.length > 0;
  return (
    <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
      A plugin runs as code on this server.{declares && " This one declares that it:"}
      {declares && <CapabilityWordsList capabilities={capabilities} />}
    </div>
  );
}
