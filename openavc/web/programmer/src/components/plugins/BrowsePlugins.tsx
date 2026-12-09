/**
 * Browse Plugins — every plugin catalog's plugins, each catalog under its
 * name, with search, category filter, install/uninstall. Mirrors
 * CommunityBrowser for drivers.
 */
import { useState, useEffect, type ReactNode } from "react";
import { Search, Download, Shield, Loader2, RefreshCw, AlertTriangle, ArrowUpCircle } from "lucide-react";
import { usePluginStore } from "../../store/pluginStore";
import { useConnectionStore } from "../../store/connectionStore";
import type { CatalogPlugin, InstalledPlugin, PluginCatalog } from "../../api/restClient";
import type { NeedsAttentionLine } from "../../api/types";
import { parseApiError } from "../../api/errors";
import { blockedByPlatform, installable, pluginUpdates, type CatalogUpdate } from "../shared/catalogUpdates";
import { catalogSections, installedAs, nothingListedBecause } from "./browseCatalogs";
import { RunsAsCode } from "./CapabilityWords";
import { BrowseAttention, BrowseInstalledMark } from "./PluginNeedsAttention";
import { CardUninstall } from "./PluginUninstall";

const CATEGORIES = [
  "All",
  "Control Surface",
  "Integration",
  "Sensor",
  "Utility",
];

const categoryMap: Record<string, string> = {
  control_surface: "Control Surface",
  integration: "Integration",
  sensor: "Sensor",
  utility: "Utility",
};

/** A card's key, and the key its error is kept under: two catalogs may list
 *  the same plugin ID. */
function cardKey(plugin: CatalogPlugin): string {
  return `${plugin.catalog}/${plugin.id}`;
}

export function BrowsePlugins() {
  const catalogPlugins = usePluginStore((s) => s.catalogPlugins);
  const catalogs = usePluginStore((s) => s.catalogs);
  const installedPlugins = usePluginStore((s) => s.installedPlugins);
  const serverUpdates = usePluginStore((s) => s.updates);
  const catalogsLoading = usePluginStore((s) => s.catalogsLoading);
  const catalogsError = usePluginStore((s) => s.catalogsError);
  const installingIds = usePluginStore((s) => s.installingIds);
  const loadCatalogs = usePluginStore((s) => s.loadCatalogs);
  const installCatalogPlugin = usePluginStore((s) => s.installCatalogPlugin);
  const updateCatalogPlugin = usePluginStore((s) => s.updateCatalogPlugin);
  const runningVersion = useConnectionStore(
    (s) => String(s.liveState["system.version"] ?? ""),
  );

  const [search, setSearch] = useState("");
  const [category, setCategory] = useState("All");
  const [installError, setInstallError] = useState<Record<string, string>>({});
  // What a card's Uninstall last said, kept apart from an install's or an
  // update's error so that neither clears the other.
  const [uninstallSaid, setUninstallSaid] = useState<Record<string, string>>({});

  useEffect(() => {
    loadCatalogs();
  }, [loadCatalogs]);

  const installedById = new Map(installedPlugins.map((p) => [p.id, p]));
  const updates = pluginUpdates(serverUpdates);
  // Plugins whose registration failed at install time. Files are on disk
  // but no PLUGIN_INFO class was registered — UI must badge these instead
  // of pretending the install succeeded (A60).
  const loadFailures = new Map(
    installedPlugins
      .filter((p) => p.status === "load_failed")
      .map((p) => [p.id, p.error ?? "Its code did not load."]),
  );

  // What the install of the plugin this card installed left unmet.
  const attentionOf = (installed: InstalledPlugin | undefined, mine: boolean) =>
    mine ? installed?.needs_attention : undefined;

  const filtered = catalogPlugins.filter((p) => {
    if (category !== "All" && (categoryMap[p.category] ?? p.category) !== category) {
      return false;
    }
    if (search) {
      const q = search.toLowerCase();
      return (
        p.name.toLowerCase().includes(q) ||
        p.id.toLowerCase().includes(q) ||
        p.description.toLowerCase().includes(q) ||
        (p.author ?? "").toLowerCase().includes(q)
      );
    }
    return true;
  });

  const sections = catalogSections(catalogs, catalogPlugins, filtered);
  const failure = nothingListedBecause(sections, catalogsError);

  const clearError = (key: string) =>
    setInstallError((prev) => {
      const next = { ...prev };
      delete next[key];
      return next;
    });
  const showError = (key: string, e: unknown) =>
    setInstallError((prev) => ({ ...prev, [key]: parseApiError(e) }));

  const handleInstall = async (plugin: CatalogPlugin) => {
    clearError(cardKey(plugin));
    try {
      await installCatalogPlugin(plugin.id, plugin.file_url);
    } catch (e) {
      showError(cardKey(plugin), e);
    }
  };

  const sayUninstall = (key: string, message: string | null) =>
    setUninstallSaid((prev) => ({ ...prev, [key]: message ?? "" }));

  const handleUpdate = async (plugin: CatalogPlugin, update: CatalogUpdate) => {
    clearError(cardKey(plugin));
    try {
      await updateCatalogPlugin(update.id, update.fileUrl);
    } catch (e) {
      showError(cardKey(plugin), e);
    }
  };

  const installedCount = catalogPlugins.filter(
    (p) => installedAs(p, installedById.get(p.id)) === "this",
  ).length;

  const card = (plugin: CatalogPlugin) => {
    const installed = installedById.get(plugin.id);
    const as = installedAs(plugin, installed);
    const mine = as === "this";
    // The server's update of the plugin this card installed; none for another's.
    const update = mine ? updates.get(plugin.id) : undefined;
    return (
      <PluginCard
        key={cardKey(plugin)}
        plugin={plugin}
        installed={mine}
        otherInstalled={as === "other"}
        installing={as !== "other" && installingIds.has(plugin.id)}
        updateAvailable={!!update && installable(update)}
        updateNeedsPlatform={update?.blockedBy ?? ""}
        updateNotForThisSystem={update?.notForThisSystem ?? ""}
        installNeedsPlatform={blockedByPlatform(runningVersion, plugin.min_openavc_version)}
        loadFailed={mine && loadFailures.has(plugin.id)}
        loadError={mine ? loadFailures.get(plugin.id) ?? null : null}
        attention={attentionOf(installed, mine)}
        error={installError[cardKey(plugin)] || uninstallSaid[cardKey(plugin)]}
        onInstall={() => handleInstall(plugin)}
        onUpdate={() => update && handleUpdate(plugin, update)}
        uninstall={
          <CardUninstall
            installed={mine ? installed : undefined}
            onError={(message) => sayUninstall(cardKey(plugin), message)}
          />
        }
      />
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", height: "100%" }}>
      {/* Header */}
      <div
        style={{
          padding: "var(--space-md)",
          borderBottom: "1px solid var(--border-color)",
          display: "flex",
          flexDirection: "column",
          gap: "var(--space-sm)",
        }}
      >
        {/* Search + Refresh */}
        <div style={{ display: "flex", gap: "var(--space-sm)" }}>
          <div
            style={{
              flex: 1,
              display: "flex",
              alignItems: "center",
              gap: "var(--space-sm)",
              padding: "var(--space-xs) var(--space-sm)",
              borderRadius: "var(--border-radius)",
              background: "var(--bg-surface)",
              border: "1px solid var(--border-color)",
            }}
          >
            <Search size={14} style={{ color: "var(--text-muted)", flexShrink: 0 }} />
            <input
              type="text"
              placeholder="Search plugins..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{
                flex: 1,
                background: "transparent",
                border: "none",
                outline: "none",
                color: "var(--text-primary)",
                fontSize: "var(--font-size-sm)",
              }}
            />
          </div>
          <button
            onClick={() => loadCatalogs(true)}
            style={{
              padding: "var(--space-xs) var(--space-sm)",
              borderRadius: "var(--border-radius)",
              background: "var(--bg-hover)",
              display: "flex",
              alignItems: "center",
            }}
            title="Refresh"
          >
            <RefreshCw size={14} />
          </button>
        </div>

        {/* Category pills */}
        <div style={{ display: "flex", gap: "var(--space-xs)", flexWrap: "wrap" }}>
          {CATEGORIES.map((cat) => (
            <button
              key={cat}
              onClick={() => setCategory(cat)}
              style={{
                padding: "2px var(--space-sm)",
                borderRadius: 12,
                background: category === cat ? "var(--accent-bg)" : "var(--bg-hover)",
                color: category === cat ? "var(--text-on-accent)" : "var(--text-secondary)",
                fontSize: 11,
                fontWeight: category === cat ? 600 : 400,
                transition: "all var(--transition-fast)",
              }}
            >
              {cat}
            </button>
          ))}
        </div>
      </div>

      {/* Content */}
      <div style={{ flex: 1, overflow: "auto", padding: "var(--space-md)" }}>
        {catalogsLoading && catalogPlugins.length === 0 && (
          <div style={{ display: "flex", alignItems: "center", justifyContent: "center", padding: "var(--space-2xl)", color: "var(--text-muted)" }}>
            <Loader2 size={20} style={{ animation: "spin 1s linear infinite", marginRight: "var(--space-sm)" }} />
            Loading plugins...
          </div>
        )}

        {failure && !catalogsLoading && (
          <div
            style={{
              padding: "var(--space-lg)",
              textAlign: "center",
              color: "var(--text-muted)",
              fontSize: "var(--font-size-sm)",
            }}
          >
            <AlertTriangle size={24} style={{ color: "var(--color-warning)", marginBottom: "var(--space-sm)" }} />
            <div>Could not load the plugin catalogs.</div>
            <div style={{ fontSize: 11, marginTop: "var(--space-xs)" }}>{failure}</div>
          </div>
        )}

        {!catalogsLoading && !failure && filtered.length === 0 && (
          <div style={{ padding: "var(--space-lg)", textAlign: "center", color: "var(--text-muted)", fontSize: "var(--font-size-sm)" }}>
            {catalogPlugins.length === 0
              ? "No plugins available yet."
              : "No matching plugins."}
          </div>
        )}

        {/* Each catalog's plugins, under its name when there is more than one */}
        {!failure && sections.map((section) =>
          section.plugins.length === 0 && !section.error ? null : (
            <div key={section.catalog.id} style={{ marginBottom: "var(--space-lg)" }}>
              {sections.length > 1 && <CatalogHeading catalog={section.catalog} />}
              {section.error && <CatalogNotLoaded catalog={section.catalog} error={section.error} />}
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "repeat(auto-fill, minmax(320px, 1fr))",
                  gap: "var(--space-md)",
                }}
              >
                {section.plugins.map(card)}
              </div>
            </div>
          ),
        )}
      </div>

      {/* Footer */}
      <div
        style={{
          padding: "var(--space-sm) var(--space-md)",
          borderTop: "1px solid var(--border-color)",
          fontSize: 11,
          color: "var(--text-muted)",
        }}
      >
        {filtered.length} of {catalogPlugins.length} plugins &middot; {installedCount} installed
      </div>
    </div>
  );
}

// ──── Catalog Heading ────

function CatalogHeading({ catalog }: { catalog: PluginCatalog }) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "baseline",
        gap: "var(--space-sm)",
        marginBottom: "var(--space-sm)",
      }}
    >
      <h3 style={{ fontSize: "var(--font-size-base)", fontWeight: 600, margin: 0 }}>{catalog.name}</h3>
      <span style={{ fontSize: 11, color: "var(--text-muted)" }}>{catalog.description}</span>
    </div>
  );
}

/** One catalog could not be fetched while another could. */
function CatalogNotLoaded({ catalog, error }: { catalog: PluginCatalog; error: string }) {
  return (
    <div
      style={{
        display: "flex",
        alignItems: "flex-start",
        gap: "var(--space-sm)",
        fontSize: "var(--font-size-sm)",
        color: "var(--text-muted)",
      }}
    >
      <AlertTriangle size={14} style={{ color: "var(--color-warning)", flexShrink: 0, marginTop: 2 }} />
      <div>
        <div>Could not load the {catalog.name} catalog.</div>
        <div style={{ fontSize: 11, marginTop: 2 }}>{error}</div>
      </div>
    </div>
  );
}

/** A card whose ID is installed from somewhere else: nothing to install. */
function OtherPluginInstalled() {
  return (
    <span
      title="Two plugins with the same ID cannot be installed together."
      style={{
        display: "flex",
        alignItems: "center",
        gap: "var(--space-xs)",
        fontSize: "var(--font-size-sm)",
        color: "var(--text-muted)",
      }}
    >
      <AlertTriangle size={14} />
      A different plugin with this ID is installed
    </span>
  );
}

// ──── Plugin Card ────

/** An installed card's action row: what it says of the plugin, then its
 *  Uninstall. */
const installedRow = {
  display: "flex",
  justifyContent: "space-between",
  alignItems: "center",
  gap: "var(--space-sm)",
} as const;

function PluginCard({
  plugin,
  installed,
  otherInstalled,
  installing,
  updateAvailable,
  updateNeedsPlatform,
  updateNotForThisSystem,
  installNeedsPlatform,
  loadFailed,
  loadError,
  attention,
  error,
  onInstall,
  onUpdate,
  uninstall,
}: {
  plugin: CatalogPlugin;
  /** This catalog's plugin is the one installed. */
  installed: boolean;
  /** A plugin from somewhere else is installed under this ID. */
  otherInstalled: boolean;
  installing: boolean;
  updateAvailable: boolean;
  /** The OpenAVC release the newer version needs, when this system is older. "" = none. */
  updateNeedsPlatform: string;
  /** Why the newer version does not run on this system. "" = it does, or there is none. */
  updateNotForThisSystem: string;
  /** The OpenAVC release this plugin needs, when this system is older. "" = installable. */
  installNeedsPlatform: string;
  loadFailed: boolean;
  loadError: string | null;
  /** What its install left unmet, from its outcome record. */
  attention?: NeedsAttentionLine[];
  error?: string;
  onInstall: () => void;
  onUpdate: () => void;
  /** The Uninstall control of the plugin this card installed. */
  uninstall?: ReactNode;
}) {
  // Why this system cannot install it: another system's plugin, or one that
  // needs a newer OpenAVC. Install is off for either.
  const notForThisSystem = plugin.not_for_this_system ?? "";
  const cannotInstall = !!notForThisSystem || !!installNeedsPlatform;
  return (
    <div
      style={{
        padding: "var(--space-md)",
        borderRadius: "var(--border-radius)",
        background: "var(--bg-surface)",
        border: "1px solid var(--border-color)",
        display: "flex",
        flexDirection: "column",
        gap: "var(--space-sm)",
      }}
    >
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start" }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ display: "flex", alignItems: "center", gap: "var(--space-xs)" }}>
            <span style={{ fontWeight: 600, fontSize: "var(--font-size-base)" }}>{plugin.name}</span>
            {plugin.verified && (
              <span title="Verified"><Shield size={12} style={{ color: "var(--accent)", flexShrink: 0 }} /></span>
            )}
          </div>
          <div style={{ fontSize: 11, color: "var(--text-muted)" }}>
            by {plugin.author} &middot; v{plugin.version}
          </div>
        </div>
      </div>

      {/* Badges */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: "var(--space-xs)" }}>
        <span
          style={{
            padding: "1px var(--space-xs)",
            borderRadius: 4,
            background: "var(--bg-hover)",
            fontSize: 10,
            color: "var(--text-muted)",
          }}
        >
          {categoryMap[plugin.category] ?? plugin.category}
        </span>
        {plugin.platforms && !plugin.platforms.includes("all") && (
          <span
            style={{
              padding: "1px var(--space-xs)",
              borderRadius: 4,
              background: "var(--bg-hover)",
              fontSize: 10,
              color: "var(--text-muted)",
            }}
          >
            {plugin.platforms.join(", ")}
          </span>
        )}
      </div>

      {/* Description */}
      <div
        style={{
          fontSize: "var(--font-size-sm)",
          color: "var(--text-secondary)",
          lineHeight: 1.4,
          overflow: "hidden",
          display: "-webkit-box",
          WebkitLineClamp: 2,
          WebkitBoxOrient: "vertical",
        }}
      >
        {plugin.description}
      </div>

      <RunsAsCode capabilities={plugin.capabilities} />

      {/* Error (transient install error) */}
      {error && (
        <div style={{ fontSize: 11, color: "var(--color-error)", padding: "var(--space-xs)", background: "rgba(244, 67, 54, 0.1)", borderRadius: 4 }}>
          {error}
        </div>
      )}

      {/* Why its code did not load. It survives a refresh: the server reads
          it from the plugin's outcome record. */}
      {!error && loadFailed && loadError && (
        <div style={{ fontSize: 11, color: "var(--color-error)", padding: "var(--space-xs)", background: "rgba(244, 67, 54, 0.1)", borderRadius: 4 }}>
          <div style={{ fontWeight: 600, marginBottom: 2 }}>Did not load</div>
          <div style={{ wordBreak: "break-word" }}>{loadError}</div>
        </div>
      )}

      <BrowseAttention pluginId={plugin.id} lines={attention} hidden={!!error} />

      {/* Action */}
      <div style={{ marginTop: "auto" }}>
        {installed ? (
          <div style={installedRow}>
            {updateAvailable && !installing ? (
              <button
                onClick={onUpdate}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--space-xs)",
                  padding: "var(--space-xs) var(--space-sm)",
                  borderRadius: "var(--border-radius)",
                  background: "var(--accent-bg)",
                  border: "none",
                  color: "var(--text-on-accent)",
                  fontSize: "var(--font-size-sm)",
                  fontWeight: 500,
                  cursor: "pointer",
                }}
              >
                <ArrowUpCircle size={14} />
                Update
              </button>
            ) : installing ? (
              <span
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--space-xs)",
                  fontSize: "var(--font-size-sm)",
                  color: "var(--text-muted)",
                }}
              >
                <Loader2 size={14} style={{ animation: "spin 1s linear infinite" }} />
                Updating...
              </span>
            ) : updateNotForThisSystem ? (
              <span
                title={updateNotForThisSystem}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--space-xs)",
                  fontSize: "var(--font-size-sm)",
                  color: "var(--text-muted)",
                }}
              >
                <AlertTriangle size={14} />
                v{plugin.version} does not run on this system
              </span>
            ) : updateNeedsPlatform ? (
              <span
                title={`v${plugin.version} needs OpenAVC ${updateNeedsPlatform} or later. Update OpenAVC first.`}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--space-xs)",
                  fontSize: "var(--font-size-sm)",
                  color: "var(--text-muted)",
                }}
              >
                <AlertTriangle size={14} />
                Needs OpenAVC v{updateNeedsPlatform}
              </span>
            ) : loadFailed ? (
              <span
                title={loadError ?? "Did not load"}
                style={{
                  display: "flex",
                  alignItems: "center",
                  gap: "var(--space-xs)",
                  fontSize: "var(--font-size-sm)",
                  color: "var(--color-error)",
                }}
              >
                <AlertTriangle size={14} />
                Did not load
              </span>
            ) : (
              <BrowseInstalledMark attention={attention} />
            )}
            {uninstall}
          </div>
        ) : otherInstalled ? (
          <OtherPluginInstalled />
        ) : (
          <>
          {notForThisSystem ? (
            <span
              data-testid="not-for-this-system"
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: "var(--space-xs)",
                marginBottom: "var(--space-xs)",
                fontSize: "var(--font-size-sm)",
                color: "var(--text-muted)",
                textAlign: "center",
              }}
            >
              <AlertTriangle size={14} style={{ flexShrink: 0 }} />
              {notForThisSystem}
            </span>
          ) : installNeedsPlatform ? (
            <span
              title={`This plugin needs OpenAVC ${installNeedsPlatform} or later. Update OpenAVC first, then install it.`}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: "var(--space-xs)",
                marginBottom: "var(--space-xs)",
                fontSize: "var(--font-size-sm)",
                color: "var(--text-muted)",
              }}
            >
              <AlertTriangle size={14} />
              Needs OpenAVC v{installNeedsPlatform}
            </span>
          ) : null}
          <button
            onClick={onInstall}
            disabled={installing || cannotInstall}
            title={installNeedsPlatform && !notForThisSystem ? `This plugin needs OpenAVC ${installNeedsPlatform} or later.` : undefined}
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: "var(--space-xs)",
              width: "100%",
              padding: "var(--space-sm)",
              borderRadius: "var(--border-radius)",
              background: installing || cannotInstall ? "var(--bg-hover)" : "var(--accent-bg)",
              color: installing || cannotInstall ? "var(--text-muted)" : "var(--text-on-accent)",
              fontSize: "var(--font-size-sm)",
              fontWeight: 500,
              cursor: installing || cannotInstall ? "default" : "pointer",
              opacity: installing ? 0.7 : 1,
            }}
          >
            {installing ? (
              <>
                <Loader2 size={14} style={{ animation: "spin 1s linear infinite" }} />
                Installing...
              </>
            ) : (
              <>
                <Download size={14} />
                Install
              </>
            )}
          </button>
          </>
        )}
      </div>
    </div>
  );
}
