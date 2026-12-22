/** A control's Style section: its own look, then what the panel does on its own for it. */
import type { ComponentProps } from "react";
import type { ProjectConfig } from "../../../api/types";
import { AutomaticProperties } from "./AutomaticProperties";
import { StyleProperties } from "./StyleProperties";

type StyleSectionProps = Omit<ComponentProps<typeof StyleProperties>, "customCss"> & { project: ProjectConfig | null | undefined };

export function StyleSection({ project, ...style }: StyleSectionProps) {
  return (
    <>
      <StyleProperties {...style} customCss={project?.ui?.custom_css ?? ""} />
      <AutomaticProperties element={style.element} onChange={style.onChange} />
    </>
  );
}
