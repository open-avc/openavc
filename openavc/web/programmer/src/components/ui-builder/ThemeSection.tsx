/**
 * The theme list the Properties panel opens on with nothing selected: the
 * project's theme, or the page on screen's own, as the switch over it says.
 * A page starts out with none of its own and is drawn in the project's, which
 * is the first choice under "This page" and puts it back. The switch starts on
 * the page for one with a theme of its own, since that is the theme on the
 * canvas; `ThemeSection` draws the list again for each page.
 */
import { useState, type ReactNode } from "react";
import type { UIPage } from "../../api/types";
import { isSubpage } from "../shared/pageType";

/** A theme as its card shows it. */
export interface ThemeCard {
  id: string;
  name: string;
  preview_colors: string[];
}

type Choose = (themeId: string) => void;

interface ThemeSectionProps {
  /** Without any, or without `onProjectTheme`, there is no list. */
  themes: ThemeCard[] | undefined;
  /** The theme the project draws (builderTheme.ts projectThemeId). */
  projectThemeId: string | undefined;
  onProjectTheme: Choose | undefined;
  /** The page on screen; without one there is only the project's. */
  page: UIPage | null;
  /** Gives the page a theme of its own; blank is the project's again. */
  onPageTheme: Choose | undefined;
}

type Scope = "project" | "page";

const SCOPES: ReadonlyArray<[Scope, string]> = [["project", "Project"], ["page", "This page"]];

export function ThemeSection({ themes = [], projectThemeId, onProjectTheme, page, onPageTheme }: ThemeSectionProps) {
  if (themes.length === 0 || !onProjectTheme) return null;
  const ofPage = page && onPageTheme ? { page, choose: onPageTheme } : null;
  return <ThemeList key={page?.id} themes={themes} ofProject={{ id: projectThemeId, choose: onProjectTheme }} ofPage={ofPage} />;
}

interface ThemeListProps {
  themes: ThemeCard[];
  ofProject: { id: string | undefined; choose: Choose };
  ofPage: { page: UIPage; choose: Choose } | null;
}

function ThemeList({ themes, ofProject, ofPage }: ThemeListProps) {
  const own = ofPage?.page.theme_id || "";
  const [scope, setScope] = useState<Scope>(own ? "page" : "project");
  return (
    <>
      <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", padding: "var(--space-xs)" }}>
        <span
          style={{
            fontSize: "var(--font-size-sm)",
            color: "var(--text-secondary)",
            textTransform: "uppercase",
            letterSpacing: "0.5px",
            fontWeight: 600,
          }}
        >
          Theme
        </span>
        {ofPage && <ScopeSwitch scope={scope} onChange={setScope} />}
      </div>

      <div
        style={{
          display: "grid",
          gridTemplateColumns: "repeat(auto-fill, minmax(100px, 1fr))",
          gap: 6,
          marginBottom: 8,
        }}
      >
        {ofPage && scope === "page"
          ? <PageCards themes={themes} projectThemeId={ofProject.id} {...ofPage} />
          : <ProjectCards themes={themes} {...ofProject} />}
      </div>

      <Note>{scopeNote(scope, own, themes)}</Note>

      <div style={{ height: 1, background: "var(--border-color)", margin: "4px 0 8px" }} />
    </>
  );
}

function ProjectCards({ themes, id, choose }: { themes: ThemeCard[] } & ThemeListProps["ofProject"]) {
  return themes.map((t) => <Card key={t.id} theme={t} title={`Switch to "${t.name}"`} selected={id === t.id} onChoose={choose} />);
}

interface PageCardsProps {
  themes: ThemeCard[];
  projectThemeId: string | undefined;
  page: UIPage;
  choose: Choose;
}

function PageCards({ themes, projectThemeId, page, choose }: PageCardsProps) {
  const own = page.theme_id || "";
  const [name, title] = isSubpage(page)
    ? ["Same as its page", "Draw it in the theme of the page it is on"]
    : ["Same as project", "Draw this page in the project's theme"];
  const preview_colors = themes.find((t) => t.id === projectThemeId)?.preview_colors ?? [];
  return (
    <>
      <Card theme={{ id: "", name, preview_colors }} title={title} selected={!own} onChoose={choose} />
      {themes.map((t) => <Card key={t.id} theme={t} title={`Draw this page in "${t.name}"`} selected={own === t.id} onChoose={choose} />)}
    </>
  );
}

/** What the list cannot show about the page on screen, or nothing. */
function scopeNote(scope: Scope, own: string, themes: ThemeCard[]): string | null {
  if (!own) return null;
  if (scope === "project") return "The page on screen has its own theme and keeps it.";
  if (themes.some((t) => t.id === own)) return null;
  return `This page's theme ("${own}") is not in this project, so the page is drawn in the project's theme.`;
}

function Note({ children }: { children: string | null }) {
  if (!children) return null;
  return <div style={{ fontSize: 11, color: "var(--text-muted)", lineHeight: 1.4, padding: "0 var(--space-xs) 4px" }}>{children}</div>;
}

function ScopeSwitch({ scope, onChange }: { scope: Scope; onChange: (scope: Scope) => void }) {
  return (
    <div role="group" aria-label="Theme for" style={{ display: "flex", border: "1px solid var(--border-color)", borderRadius: 4, overflow: "hidden" }}>
      {SCOPES.map(([value, label]) => (
        <button
          key={value}
          type="button"
          aria-pressed={scope === value}
          onClick={() => onChange(value)}
          style={{
            padding: "2px 8px",
            fontSize: 11,
            border: "none",
            cursor: "pointer",
            background: scope === value ? "var(--accent)" : "transparent",
            color: scope === value ? "#fff" : "var(--text-secondary)",
          }}
        >
          {label}
        </button>
      ))}
    </div>
  );
}

interface CardProps {
  theme: ThemeCard;
  title: string;
  selected: boolean;
  onChoose: Choose;
}

function Card({ theme, title, selected, onChoose }: CardProps): ReactNode {
  return (
    <button
      type="button"
      onClick={() => onChoose(theme.id)}
      title={title}
      aria-pressed={selected}
      style={{
        padding: 6,
        borderRadius: 6,
        border: selected ? "2px solid var(--accent)" : "1px solid var(--border-color)",
        background: selected ? "var(--accent-dim, rgba(138,180,147,0.12))" : "var(--bg-surface)",
        cursor: "pointer",
        textAlign: "center",
      }}
    >
      <div style={{ display: "flex", gap: 2, justifyContent: "center", marginBottom: 3 }}>
        {(theme.preview_colors || []).slice(0, 4).map((c, i) => (
          <div
            key={i}
            style={{ width: 14, height: 14, borderRadius: 3, backgroundColor: c, border: "1px solid rgba(128,128,128,0.3)" }}
          />
        ))}
      </div>
      <div style={{ fontSize: 10, fontWeight: selected ? 600 : 400, color: "var(--text-primary)" }}>{theme.name}</div>
    </button>
  );
}
