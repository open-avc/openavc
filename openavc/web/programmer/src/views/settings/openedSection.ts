/** Settings opened at a section another screen asked for:
 *  `navigateTo("settings", { type: "section", id })` scrolls to the element
 *  whose id is `sectionAnchor(id)`. A section that waits on a server read
 *  (the trusted certificate card draws once the certificate status is in) is
 *  scrolled to when it is drawn, once. */
import { useEffect, useState } from "react";

import { useNavigationStore } from "../../store/navigationStore";

/** The element id a section is opened at. */
export function sectionAnchor(id: string): string {
  return `settings-section-${id}`;
}

export function useOpenedSection(): void {
  const [wanted, setWanted] = useState<string | null>(null);

  useEffect(() => {
    const focus = useNavigationStore.getState().consumeFocus();
    if (focus?.type === "section" && focus.id) setWanted(focus.id);
  }, []);

  // After every render until the section is there.
  useEffect(() => {
    if (!wanted) return;
    const section = document.getElementById(sectionAnchor(wanted));
    if (!section) return;
    section.scrollIntoView({ block: "start" });
    setWanted(null);
  });
}
