/**
 * What the panel does on its own across the whole project, for the rows where
 * one control differs from it (AutomaticProperties.tsx): the project's panel
 * settings, and what opens Panel Settings > Automatic behavior. The Builder's
 * right panel provides both.
 */
import { createContext } from "react";
import type { UISettings } from "../../../api/types";

export interface AutomaticPanel {
  settings?: Partial<UISettings>;
  open?: () => void;
}

export const AutomaticPanelContext = createContext<AutomaticPanel>({});
