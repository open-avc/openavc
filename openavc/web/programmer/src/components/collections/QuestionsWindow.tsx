/** The window that asks what a collection connects to, or shows a script to
 *  read before it is added. What is picked in it is kept when it is closed. */
import type { ReactNode } from "react";
import { InlineError } from "../shared/InlineError";
import { Modal } from "../shared/Modal";
import { ChoiceTable } from "./ChoiceTable";
import type { Choices } from "./useChoices";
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

/** The questions in it, with why the last pick or the whole of it did not work. */
export function Questions({ questions, failure }: { questions: Choices; failure: string | null }) {
  return (
    <>
      <ChoiceTable questions={questions} />
      <InlineError message={failure ?? questions.failure} />
      {questions.failure && <button className={styles.link} onClick={questions.retry}>Try again</button>}
    </>
  );
}

/** Whether what is shown is not what was picked last, so that it is not to be used. */
export const isBehind = ({ asking, failure }: Choices) => asking || failure !== null;
