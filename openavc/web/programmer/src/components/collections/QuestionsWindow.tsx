/** The window that asks what a collection connects to, or shows a script to
 *  read before it is added. What is picked in it is kept when it is closed. */
import type { ReactNode } from "react";
import { Modal } from "../shared/Modal";
import styles from "./collections.module.css";

export interface QuestionsWindowProps {
  title: string;
  action: string;
  onAction: () => void;
  disabled: boolean;
  onClose: () => void;
  children: ReactNode;
}

export function QuestionsWindow({ title, action, onAction, disabled, onClose, children }: QuestionsWindowProps) {
  return (
    <Modal onClose={onClose} label={title} closeOnBackdrop={false} panelStyle={{ width: "min(820px, 94vw)", padding: "var(--space-xl)" }}>
      <div className={styles.window}>
        <h3 style={{ fontSize: "var(--font-size-lg)" }}>{title}</h3>
        {children}
        <div className={styles.actions}>
          <button className={styles.button} onClick={onClose}>Cancel</button>
          <button className={styles.primary} onClick={onAction} disabled={disabled}>{action}</button>
        </div>
      </div>
    </Modal>
  );
}
