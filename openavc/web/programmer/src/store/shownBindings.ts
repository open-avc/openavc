/** The control whose bindings are to be brought into view in the Properties
 *  panel, by whatever points a person at what the control does. */
import { create } from "zustand";

interface ShownBindings {
  of: string | null;
}

export const useShownBindings = create<ShownBindings>(() => ({ of: null }));

export const showBindings = (element: string) => useShownBindings.setState({ of: element });
