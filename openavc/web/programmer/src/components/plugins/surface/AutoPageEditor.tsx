/**
 * Page automation — jump to a button page when system state changes.
 */
import type { ConditionGroup } from "../../shared/ConditionGroupEditor";
import { RuleList } from "./RuleList";
import type { SurfaceLayout } from "./types";

interface AutoPageRule {
  page?: number;
  when?: ConditionGroup;
}

export function AutoPageEditor({
  layout,
  config,
  onConfigChange,
}: {
  layout: SurfaceLayout;
  config: Record<string, unknown>;
  onConfigChange: (config: Record<string, unknown>) => void;
}) {
  const rules = (config.auto_page as AutoPageRule[] | undefined) ?? [];
  const maxPages = layout.max_pages ?? 10;
  const pageNames = (config.page_names as Record<string, string> | undefined) ?? {};

  const setRules = (next: AutoPageRule[]) => {
    onConfigChange({ ...config, auto_page: next });
  };

  return (
    <div style={{ maxWidth: 560 }}>
      {rules.length === 0 ? (
        <div style={{ fontSize: 12, color: "var(--text-muted)", marginBottom: "var(--space-sm)" }}>
          No rules yet. Example: switch to an "Off Hours" page when the room
          powers down.
        </div>
      ) : (
        <div style={{ fontSize: 11, color: "var(--text-muted)", marginBottom: "var(--space-sm)" }}>
          Rules are checked in order; the first match wins.
        </div>
      )}

      <RuleList
        rules={rules}
        setRules={setRules}
        anyHint="Switches to this page when any condition is true."
        allHint="Switches to this page when all conditions are true."
        addLabel="+ Add paging rule"
        newRule={{ page: 0, when: { key: "", operator: "truthy" } }}
        sets={(rule, update) => (
          <>
            <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>Switch to</span>
            <select
              value={rule.page ?? 0}
              onChange={(e) => update({ page: Number(e.target.value) })}
              style={{
                padding: "4px 8px",
                borderRadius: "var(--border-radius)",
                border: "1px solid var(--border-color)",
                background: "var(--bg-primary)",
                color: "var(--text-primary)",
                fontSize: "var(--font-size-sm)",
              }}
            >
              {Array.from({ length: maxPages }, (_, p) => (
                <option key={p} value={p}>{pageNames[String(p)] || `Page ${p + 1}`}</option>
              ))}
            </select>
          </>
        )}
      />
    </div>
  );
}
