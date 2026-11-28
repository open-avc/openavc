/**
 * What a colour field says when the colour it shows is a theme colour it
 * follows rather than one of its own: "Follows Accent". The Properties panel's
 * colour rows (InlineColorPicker) and the Theme Studio's (ColorField) both
 * say it this way.
 */
export function FollowsMark({ label, fontSize = 10 }: { label: string; fontSize?: number }) {
  return (
    <span
      title={`Changes with the theme's ${label} color`}
      style={{ fontSize, color: "var(--text-muted)", whiteSpace: "nowrap" }}
    >
      Follows {label}
    </span>
  );
}
